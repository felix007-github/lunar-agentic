"""Business adapters keep public AI settings and the internal client credential only."""

import httpx
import pytest

from lunar_api import config as configuration
from lunar_api.app import create_user_app
from lunar_api.common.studio.errors import ServiceError
from lunar_api.config import Settings
from tests.database import TestClient, database_for


def test_role_configuration_does_not_retain_model_or_business_credentials(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        env_file=None,
        environ={
            "DATABASE_URL": "postgresql://test:private@127.0.0.1:55432/test_db",
            "AUTH_COOKIE_SECURE": "false",
            "AI_GATEWAY_TENANT_KEY": "shared-private-key",
            "SEARCH_AI_API_KEY": "search-private-key",
            "STUDIO_AI_EMBEDDING_API_KEY": "embedding-private-key",
            "STUDIO_QDRANT_API_KEY": "vector-private-key",
            "AI_MODEL": "shared-public-model",
            "STUDIO_AI_MODEL": "document-public-model",
            "LUNAR_AI_URL": "http://127.0.0.1:8100",
            "LUNAR_AI_TOKEN": "internal-client-credential-12345",
        },
    )
    assert settings.database_url is not None
    for config in (settings.search_config, settings.studio_config):
        assert not any(key.endswith(("_API_KEY", "_TENANT_KEY")) for key in config)
        assert not any(key.startswith(("DATABASE_", "AUTH_")) for key in config)
        assert config["LUNAR_AI_TOKEN"] == "internal-client-credential-12345"
        assert config["LUNAR_AI_URL"] == "http://127.0.0.1:8100"
    assert settings.search_config["AI_MODEL"] == "shared-public-model"
    assert settings.studio.ai_model == "document-public-model"


def test_retired_tool_transport_configuration_is_no_longer_an_adapter(tmp_path):
    import pytest

    settings = Settings(
        data_dir=tmp_path, env_file=None, environ={"TOOLS_MCP_URL": "http://127.0.0.1:4422/retired"}
    )
    assert not hasattr(settings, "tools_mcp_url")
    assert not hasattr(settings, "tools_mcp_enabled")
    with pytest.raises(TypeError):
        Settings(
            data_dir=tmp_path,
            env_file=None,
            environ={},
            tools_mcp_url="http://127.0.0.1:4422/retired",
        )


def test_api_capacity_reads_the_public_ai_service_setting(tmp_path, monkeypatch):
    monkeypatch.setattr(configuration, "load_config", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(configuration, "public_model_config", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        configuration,
        "public_service_config",
        lambda **_kwargs: {"SEARCH_MODEL_CONCURRENCY": "5"},
    )
    settings = Settings(data_dir=tmp_path, environ={})
    assert settings.search_model_concurrency == 5
    isolated = Settings(data_dir=tmp_path, env_file=None, environ={"SEARCH_MODEL_CONCURRENCY": "3"})
    assert isolated.search_model_concurrency == 3


@pytest.mark.parametrize("retrieval", [False, True])
def test_studio_uses_the_resolved_internal_connection_and_owned_http_pool(
    tmp_path, monkeypatch, retrieval
):
    requests = []
    pools = []
    original_client = httpx.AsyncClient

    def unavailable(request):
        requests.append(request)
        return httpx.Response(
            503,
            json={
                "error": {
                    "status": 503,
                    "code": "ai-unavailable",
                    "message": "Fixture unavailable.",
                }
            },
        )

    def client_factory(**kwargs):
        pool = original_client(transport=httpx.MockTransport(unavailable), **kwargs)
        pools.append(pool)
        return pool

    monkeypatch.setattr(httpx, "AsyncClient", client_factory)
    connection = {
        "AI_PROVIDER": "gateway",
        "RETRIEVAL_PROVIDER": "qdrant" if retrieval else "none",
        "LUNAR_AI_URL": "http://configured-studio.test:18100",
        "LUNAR_AI_TOKEN": "resolved-studio-connection-credential-12345",
    }
    provider = type("DisabledModel", (), {"public": lambda self: {"configured": False}})()
    app = create_user_app(
        Settings(data_dir=tmp_path / "data", env_file=None, environ={}, studio_config=connection),
        database=database_for(tmp_path / "database"),
        overrides={"search_provider": provider},
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        studio = app.state.studio
        assert studio.provider.client.client is pools[0]
        with pytest.raises(ServiceError) as failure:
            if retrieval:
                assert studio.retrieval.client is studio.provider.client
                client.portal.call(studio.retrieval._call, "retrieval.describe", {})
            else:
                client.portal.call(studio.provider.respond, {})
        assert failure.value.status == 503
        assert requests
        assert all(
            str(request.url).startswith(connection["LUNAR_AI_URL"] + "/") for request in requests
        )
        assert all(
            request.headers["X-Lunar-AI-Token"] == connection["LUNAR_AI_TOKEN"]
            for request in requests
        )
    assert all(pool.is_closed for pool in pools)
