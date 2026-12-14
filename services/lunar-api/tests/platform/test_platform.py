"""Composition regressions spanning the real business modules and local stores."""

import httpx
import pytest
from starlette.routing import Mount

from lunar_api import config
from lunar_api.config import Settings
from tests.database import TestClient
from tests.factories import create_app


def settings(directory, **kwargs):
    return Settings(data_dir=directory, environ={}, env_file=None, **kwargs)


def test_one_application_routes_and_zero_model_history(tmp_path, monkeypatch):
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("Opening the application or local history must not call HTTP")

    monkeypatch.setattr(httpx.AsyncClient, "request", forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "post", forbidden)
    app = create_app(settings(tmp_path))
    assert not any(isinstance(route, Mount) for route in app.routes)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        health = client.get("/health").json()
        assert health["service"] == "lunar-api"
        assert health["modules"] == ["documents", "studio", "search", "citations"]
        paths = client.get("/openapi.json").json()["paths"]
        for path in (
            "/api/files",
            "/api/html-documents",
            "/api/ai-editor/chat",
            "/api/ai-editor/runs/{identifier}",
            "/api/legal/chat",
            "/api/legal/chat/requests/{identifier}",
        ):
            assert path in paths
        assert "/api/review-cases" not in paths
        assert client.get("/api/review-cases").status_code == 200
        assert not any(path.startswith(("/api/flows", "/api/rsi", "/internal/")) for path in paths)
        for path in ("state", "records", "records/legacy", "runs", "runs/legacy"):
            assert client.get("/api/flows/" + path).status_code == 404
        for path in (
            "state",
            "runs",
            "legal",
            "conversations",
            "memory",
            "evolution/tasks",
            "evaluations/import",
        ):
            assert client.get("/api/rsi/" + path).status_code == 404
            assert (
                client.post(
                    "/api/rsi/" + path,
                    json={},
                    headers={"Origin": "http://127.0.0.1:5100"},
                ).status_code
                == 404
            )
        assert not hasattr(app.state, "loop")
        assert not (tmp_path / "loop").exists()
        assert app.state.studio.chat.store.store is app.state.documents.store


def test_search_history_and_execution_survive_restart(tmp_path):
    origin = {"Origin": "http://127.0.0.1:5100"}
    app = create_app(settings(tmp_path))
    request_id = "saved-request"
    question = "保存的原问题"
    result = {
        "id": request_id,
        "createdAt": "2026-11-27T01:00:00Z",
        "task": {"title": "保存的搜索", "question": question},
        "text": "保存的原回答",
        "summary": {"conclusion": "保存的原回答"},
        "sources": [],
        "skillId": "legal-v1",
        "kind": "reply",
        "trace": [
            {
                "id": "understand",
                "kind": "understand_question",
                "name": "理解问题与对话上下文",
                "status": "success",
            }
        ],
    }
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post("/api/legal/conversations", headers=origin, json={})
        assert response.status_code == 200
        identifier = response.json()["id"]
        result["conversationId"] = identifier
        repository = app.state.search.repository
        repository.begin_turn(identifier, question, request_id)
        repository.finish_turn(identifier, result)
    with TestClient(create_app(settings(tmp_path)), base_url="http://127.0.0.1:8000") as client:
        history = client.get("/api/legal/conversations/" + identifier)
        assert history.status_code == 200
        assert [message["content"] for message in history.json()["messages"]] == [
            question,
            result["text"],
        ]
        assert client.get("/api/legal/chat/requests/" + request_id).json() == history.json()
        assert client.get("/api/legal/searches/" + request_id).status_code == 404
        assert not (tmp_path / "loop").exists()


@pytest.mark.parametrize("path", ["/api/legal/conversations"])
def test_single_host_and_origin_policy_for_write_modules(tmp_path, path):
    with TestClient(create_app(settings(tmp_path)), base_url="http://127.0.0.1:8000") as client:
        assert client.post(path, json={}).status_code == 403
        assert (
            client.post(path, json={}, headers={"Origin": "https://external.invalid"}).status_code
            == 403
        )
        assert client.get("/health", headers={"Host": "external.invalid"}).status_code == 403
        assert (
            client.post(path, json={}, headers={"Origin": "http://127.0.0.1:5100"}).status_code
            == 200
        )


def test_source_import_has_no_global_application_or_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    import lunar_api.app as application
    import tests.applications.documents as documents

    assert not hasattr(application, "app")
    assert not hasattr(documents, "app")
    assert list(tmp_path.iterdir()) == []


def test_scoped_configuration_and_private_data_override(tmp_path):
    env = tmp_path / "platform.env"
    env.write_text(
        "AI_MODEL=common\nSTUDIO_AI_MODEL=studio\nSEARCH_AI_MODEL=search\n", encoding="utf-8"
    )
    value = Settings(
        data_dir=tmp_path / "data",
        env_file=env,
        environ={"SEARCH_AI_MODEL": "search-process"},
    )
    assert [
        value.studio_config["AI_MODEL"],
        value.search_config["AI_MODEL"],
    ] == ["studio", "search-process"]
    assert value.paths == {name: (tmp_path / "data" / name).resolve() for name in config.ROLES}
    assert "AI_MODEL" not in repr(value)


def test_common_reference_and_process_role_overrides(tmp_path):
    reference = tmp_path / "model.env"
    reference.write_text(
        "AI_MODEL=reference\nAI_API_KEY=tenant-key-for-secret-redaction\n", encoding="utf-8"
    )
    value = Settings(
        data_dir=tmp_path,
        env_file=None,
        environ={"AI_ENV_FILE": str(reference), "SEARCH_AI_MODEL": "search"},
    )
    assert value.studio_config["AI_MODEL"] == "reference"
    assert value.search_config["AI_MODEL"] == "search"
    assert "tenant-key-for-secret-redaction" not in repr(value)


def test_old_service_directories_and_configs_are_ignored_read_only(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "repository_root", lambda: tmp_path)
    roots = {
        role: tmp_path / "services" / name
        for role, name in zip(
            config.ROLES, ("core-service", "orchestrator", "legal-search"), strict=True
        )
    }
    for role, directory in roots.items():
        (directory / ("data" if role in ("documents", "studio") else ".data")).mkdir(parents=True)
        (directory / ".env").write_text("AI_MODEL=" + role, encoding="utf-8")
    before = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))
    value = Settings(env_file=None, environ={})
    assert value.paths["documents"] == tmp_path / "data/documents"
    assert value.paths["search"] == tmp_path / "data/search"
    assert "AI_MODEL" not in value.search_config
    assert before == sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))


def test_custom_port_and_origin_are_one_platform_configuration(tmp_path):
    value = settings(tmp_path, port=18440, frontend_port=18441)
    with TestClient(create_app(value), base_url="http://127.0.0.1:18440") as client:
        assert client.get("/health").status_code == 200
        assert client.get("/health", headers={"Host": "127.0.0.1:8000"}).status_code == 403
        assert (
            client.post(
                "/api/legal/conversations", json={}, headers={"Origin": "http://127.0.0.1:18441"}
            ).status_code
            == 200
        )


def test_browser_chat_preflight_allows_turn_and_run_headers(tmp_path):
    with TestClient(create_app(settings(tmp_path)), base_url="http://127.0.0.1:8000") as client:
        response = client.options(
            "/api/ai-editor/chat",
            headers={
                "Origin": "http://127.0.0.1:5100",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,X-Chat-Turn-Id,X-Agent-Run-Id",
            },
        )
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5100"


@pytest.mark.parametrize("use_environment", [False, True])
def test_explicit_private_root_cannot_be_overridden_by_old_role_paths(tmp_path, use_environment):
    private = tmp_path / "private"
    previous = tmp_path / "must-not-open"
    environment = {role.upper() + "_DATA_DIR": str(previous / role) for role in config.ROLES}
    if use_environment:
        environment["DATA_DIR"] = str(private)
    value = Settings(
        data_dir=None if use_environment else private,
        env_file=None,
        environ=environment,
    )
    assert value.paths == {role: private / role for role in config.ROLES}
    with TestClient(create_app(value), base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health").status_code == 200
    assert not previous.exists()


def test_resolved_role_settings_do_not_reload_ambient_model_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER", "gateway")
    monkeypatch.setenv("AI_GATEWAY_ENDPOINT", "http://external.invalid/v1")
    monkeypatch.setenv("AI_GATEWAY_TENANT_KEY", "ambient-secret")
    monkeypatch.setenv("AI_MODEL", "ambient-model")
    value = settings(tmp_path)
    assert value.studio.ai_provider == "none"
    assert value.studio.ai_model is None
    assert value.search_config.get("AI_MODEL") is None
    explicit = settings(
        tmp_path / "explicit",
        studio_config={
            "AI_PROVIDER": "gateway",
            "AI_GATEWAY_ENDPOINT": "http://fixture.invalid/v1",
            "AI_GATEWAY_TENANT_KEY": "fixture-secret",
            "AI_MODEL": "explicit-model",
        },
    )
    app = create_app(explicit)
    with TestClient(app, base_url="http://127.0.0.1:8000"):
        provider_settings = app.state.studio.settings
        assert provider_settings.ai_provider == "gateway"
        assert provider_settings.ai_model == "explicit-model"
        assert not hasattr(provider_settings, "ai_gateway_tenant_key")
        assert not hasattr(app.state.studio.provider.client, "key")


def test_repository_data_root_is_preferred_after_complete_migration(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "repository_root", lambda: tmp_path)
    for role, old_name in zip(
        config.ROLES, ("core-service", "orchestrator", "legal-search"), strict=True
    ):
        (
            tmp_path
            / "services"
            / old_name
            / ("data" if role in ("documents", "studio") else ".data")
        ).mkdir(parents=True)
        (tmp_path / "data" / role).mkdir(parents=True)
    value = Settings(env_file=None, environ={})
    assert value.data_dir == tmp_path / "data"
    assert value.paths == {role: tmp_path / "data" / role for role in config.ROLES}


def test_installed_application_data_default_uses_its_working_project(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "repository_root", lambda: None)
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    value = Settings(
        env_file=None,
        environ={},
    )
    assert value.data_dir == tmp_path / "data"
