"""Remote worker pins reject model/code changes before any paid computation."""

import asyncio
import json
from contextlib import AsyncExitStack
from pathlib import Path

import httpx
import pytest

from lunar_ai import identity as identity_module
from lunar_ai.app import components as app_module
from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings, internal_token, public_service_config
from lunar_ai.errors import AIServiceError

TOKEN = "identity-test-internal-credential-123456"


class Router(httpx.AsyncBaseTransport):
    def __init__(self, app):
        self.app = app

    async def handle_async_request(self, request):
        return await httpx.ASGITransport(app=self.app).handle_async_request(request)


def settings(tmp_path, **overrides):
    return Settings(
        env_file=tmp_path / "empty.env",
        environ={
            "LUNAR_AI_TOKEN": TOKEN,
            "AI_GATEWAY_ENDPOINT": "https://model.test/v1",
            "AI_GATEWAY_TENANT_KEY": "private-model-credential",
            "AI_MODEL": "model-one",
            **overrides,
        },
    )


@pytest.mark.parametrize("payload", [{}, {"role": "unknown"}, {"role": []}])
def test_invalid_identity_role_is_rejected_before_streaming(tmp_path, payload):
    async def scenario():
        app = create_app(settings(tmp_path))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://worker.test"
        ) as client:
            response = await client.post(
                "/internal/execute",
                headers={"X-Lunar-AI-Token": TOKEN},
                json={"operation": "system.identity", "payload": payload, "stream": True},
            )
        assert response.status_code == 422
        assert response.headers["content-type"] == "application/json"
        assert response.json()["error"]["code"] == "invalid-model-role"

    asyncio.run(scenario())


def test_model_change_rejects_old_pin_before_upstream_and_keeps_clients_independent(tmp_path):
    async def scenario():
        models = []

        def complete(request):
            models.append(json.loads(request.content)["model"])
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(complete)) as upstream:
            first = create_app(settings(tmp_path), overrides={"http_client": upstream})
            second = create_app(
                settings(tmp_path, AI_MODEL="model-two"), overrides={"http_client": upstream}
            )
            async with AsyncExitStack() as stack:
                await stack.enter_async_context(first.router.lifespan_context(first))
                await stack.enter_async_context(second.router.lifespan_context(second))
                router = Router(first)
                http = await stack.enter_async_context(httpx.AsyncClient(transport=router))
                client = AIClient("http://worker.test", TOKEN, client=http)
                one = await client.identity("search")
                assert "private-model-credential" not in json.dumps(one)
                assert TOKEN not in json.dumps(one)
                bound_one = client.bind(one)
                assert await bound_one.call(
                    "model.complete", {"role": "search", "messages": []}
                ) == {"text": "ok"}
                router.app = second
                two = await client.identity("search")
                assert one["implementationFingerprint"] == two["implementationFingerprint"]
                assert one["configurationFingerprint"] != two["configurationFingerprint"]
                with pytest.raises(AIServiceError) as failure:
                    await bound_one.call("model.complete", {"role": "search", "messages": []})
                assert failure.value.status == 409
                assert models == ["model-one"]
                bound_two = client.bind(two)
                assert await bound_two.call(
                    "model.complete", {"role": "search", "messages": []}
                ) == {"text": "ok"}
                assert models == ["model-one", "model-two"]
                assert client.bound_identity is None
                assert bound_one.bound_identity == one
                assert bound_two.bound_identity == two
                with pytest.raises(AIServiceError) as wrong_role:
                    await bound_two.call("model.complete", {"role": "studio", "messages": []})
                assert wrong_role.value.status == 409
                assert len(models) == 2

    asyncio.run(scenario())


def test_implementation_fingerprint_covers_package_content_and_dependencies(tmp_path, monkeypatch):
    original = identity_module.implementation_fingerprint()
    assert len(original) == 64 and set(original) <= set("0123456789abcdef")
    directory = Path(identity_module.__file__).parent
    package = tmp_path / "lunar_ai"
    for source in directory.rglob("*"):
        if source.is_file() and source.suffix in (".py", ".json"):
            target = package / source.relative_to(directory)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    monkeypatch.setattr(identity_module, "__file__", str(package / "identity.py"))
    assert identity_module.implementation_fingerprint() == original

    for relative in ("integrations/models/client.py", "schemas/studio/contracts/proposal.json"):
        target = package / relative
        contents = target.read_bytes()
        target.write_bytes(contents + b"\n")
        assert identity_module.implementation_fingerprint() != original
        target.write_bytes(contents)

    monkeypatch.setattr(identity_module, "version", lambda name: "changed-dependency-version")
    assert identity_module.implementation_fingerprint() != original


def test_implementation_identity_is_frozen_for_the_running_app(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "implementation_fingerprint", lambda: "a" * 64)
    first = create_app(settings(tmp_path))
    monkeypatch.setattr(app_module, "implementation_fingerprint", lambda: "b" * 64)
    second = create_app(settings(tmp_path))
    assert first.state.context.identities["search"]["implementationFingerprint"] == "a" * 64
    assert second.state.context.identities["search"]["implementationFingerprint"] == "b" * 64
    assert (
        first.state.context.identities["search"]["fingerprint"]
        != second.state.context.identities["search"]["fingerprint"]
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("STUDIO_AI_EMBEDDING_MODEL", "different-embedding"),
        ("STUDIO_QDRANT_URL", "http://other-vector.test:6333"),
        ("STUDIO_QDRANT_API_KEY", "different-private-key"),
        ("STUDIO_RETRIEVAL_PROVIDER", "qdrant"),
    ],
)
def test_retrieval_configuration_is_part_of_studio_and_data_bank_identity(tmp_path, key, value):
    first = create_app(settings(tmp_path))
    second = create_app(settings(tmp_path, **{key: value}))
    assert (
        first.state.context.identities["studio"]["fingerprint"]
        != second.state.context.identities["studio"]["fingerprint"]
    )
    assert (
        first.state.context.identities["search"]["fingerprint"]
        != second.state.context.identities["search"]["fingerprint"]
    )
    assert value not in json.dumps(second.state.context.identities["studio"])


def test_disabled_studio_does_not_advertise_a_configured_model(tmp_path):
    app = create_app(settings(tmp_path, STUDIO_AI_PROVIDER="none"))
    assert app.state.context.identities["studio"]["model"]["configured"] is False
    assert app.state.context.identities["search"]["model"]["configured"] is True


@pytest.mark.parametrize("character", ["\x00", "\x1f", " ", "\x7f", "中"])
def test_internal_credential_rejects_nonprintable_characters(character):
    with pytest.raises(ValueError, match="printable ASCII"):
        internal_token({"LUNAR_AI_TOKEN": "a" * 32 + character})


def test_shared_internal_directory_must_not_depend_on_service_working_directory(
    tmp_path, monkeypatch
):
    api = tmp_path / "api"
    ai = tmp_path / "ai"
    api.mkdir()
    ai.mkdir()
    shared = tmp_path / "shared"
    monkeypatch.chdir(api)
    with pytest.raises(ValueError, match="absolute path"):
        internal_token({"LUNAR_INTERNAL_DIR": "relative"})
    first = internal_token({"LUNAR_INTERNAL_DIR": str(shared)})
    monkeypatch.chdir(ai)
    second = internal_token({"LUNAR_INTERNAL_DIR": str(shared)})
    assert first == second
    assert not (api / "relative").exists()


def test_existing_internal_credential_rejects_delete_control_character(tmp_path):
    (tmp_path / "ai-service.token").write_text("a" * 32 + "\x7f", encoding="ascii")
    with pytest.raises(ValueError, match="printable ASCII"):
        internal_token({"LUNAR_INTERNAL_DIR": str(tmp_path)})


def test_public_service_budget_uses_ai_layer_order(tmp_path):
    env = tmp_path / "ai.env"
    env.write_text("SEARCH_MODEL_CONCURRENCY=5\nAI_API_KEY=private\n", encoding="utf-8")
    assert public_service_config(environ={}, env_file=env) == {"SEARCH_MODEL_CONCURRENCY": "5"}
    assert public_service_config(environ={"SEARCH_MODEL_CONCURRENCY": "3"}, env_file=env) == {
        "SEARCH_MODEL_CONCURRENCY": "3"
    }
