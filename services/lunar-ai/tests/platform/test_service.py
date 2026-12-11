import asyncio
import json
from pathlib import Path

import httpx
import pytest

from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings
from lunar_ai.errors import AIServiceError

TOKEN = "test-internal-token-" + "x" * 32


class Model:
    async def complete(self, messages, on_delta=None):
        return "received: " + messages[-1]["content"]

    async def stream(self, messages):
        yield "first"
        yield " second"


def app(**overrides):
    settings = Settings(environ={"LUNAR_AI_TOKEN": TOKEN}, env_file=Path("missing-test.env"))
    return create_app(settings, overrides={"models": {"search": Model()}, **overrides})


def test_compute_boundary_requires_internal_auth_and_rejects_browser_origin():
    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app()), base_url="http://ai.test"
        ) as client:
            assert (await client.get("/health")).json()["service"] == "lunar-ai"
            body = {
                "operation": "model.complete",
                "payload": {"role": "search", "messages": [{"role": "user", "content": "hello"}]},
            }
            assert (await client.post("/internal/execute", json=body)).status_code == 401
            assert (
                await client.post(
                    "/internal/execute",
                    json=body,
                    headers={"X-Lunar-AI-Token": TOKEN, "Origin": "http://127.0.0.1:5100"},
                )
            ).status_code == 401
            response = await client.post(
                "/internal/execute", json=body, headers={"X-Lunar-AI-Token": TOKEN}
            )
            assert response.json() == {"result": {"text": "received: hello"}}
            body["payload"]["endpoint"] = "http://attacker.test"
            assert (
                await client.post(
                    "/internal/execute", json=body, headers={"X-Lunar-AI-Token": TOKEN}
                )
            ).status_code == 422

    asyncio.run(scenario())


def test_sdk_complete_stream_and_terminal_failure():
    async def scenario():
        async def fail(payload, context):
            async def output():
                yield {"type": "delta", "text": "partial"}
                raise RuntimeError("sensitive-upstream-body-and-password")

            return output()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app(operations={"test.failure": fail}))
        ) as http:
            client = AIClient("http://ai.test", TOKEN, client=http)
            payload = {"role": "search", "messages": [{"role": "user", "content": "hello"}]}
            assert await client.call("model.complete", payload) == {"text": "received: hello"}
            assert [event async for event in client.stream("model.stream", payload)] == [
                {"type": "delta", "text": "first"},
                {"type": "delta", "text": " second"},
            ]
            seen = []
            with pytest.raises(AIServiceError) as caught:
                async for event in client.stream("test.failure", {}):
                    seen.append(event)
            assert seen == [{"type": "delta", "text": "partial"}]
            assert caught.value.code == "ai-execution-failed"
            assert "password" not in str(caught.value)
            with pytest.raises(AIServiceError) as caught:
                await client.call("unknown.operation", {})
            assert caught.value.status == 404

    asyncio.run(scenario())


def test_truncated_internal_stream_is_never_a_success():
    async def scenario():
        async def truncated(request):
            return httpx.Response(200, text=json.dumps({"type": "delta", "text": "half"}) + "\n")

        async with httpx.AsyncClient(transport=httpx.MockTransport(truncated)) as http:
            client = AIClient("http://ai.test", TOKEN, client=http)
            with pytest.raises(AIServiceError) as caught:
                [event async for event in client.stream("model.stream", {})]
            assert caught.value.code == "ai-incomplete-stream"

    asyncio.run(scenario())


def test_role_configuration_is_explicit_and_excludes_business_secrets(monkeypatch):
    from lunar_ai.config import public_model_config

    monkeypatch.setenv("AI_MODEL", "unrelated-process-model")
    values = {
        "LUNAR_AI_TOKEN": TOKEN,
        "DATABASE_URL": "postgresql://private-password",
        "AUTH_SECRET": "private-cookie",
        "AI_MODEL": "default-model",
        "STUDIO_AI_PROVIDER": "gateway",
        "STUDIO_AI_MODEL": "studio-model",
        "STUDIO_AI_GATEWAY_ENDPOINT": "http://studio.test/v1",
        "STUDIO_AI_GATEWAY_TENANT_KEY": "private-studio-key",
        "STUDIO_QDRANT_COLLECTION": "company_chunks",
    }
    settings = Settings(environ=values, env_file=Path("missing-test.env"))
    assert settings.role_config("search")["AI_MODEL"] == "default-model"
    assert settings.studio.ai_model == "studio-model"
    assert "DATABASE_URL" not in settings.values and "AUTH_SECRET" not in settings.values
    assert "DATABASE_URL" not in settings.role_config("search")
    public = public_model_config("studio", environ=values, env_file=Path("missing-test.env"))
    assert public["QDRANT_COLLECTION"] == "company_chunks"
    assert "private-studio-key" not in str(public)


def test_internal_token_generation_is_shared_and_race_safe(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from lunar_ai.config import internal_token

    values = {"LUNAR_INTERNAL_DIR": str(tmp_path / "internal")}
    with ThreadPoolExecutor(max_workers=8) as workers:
        tokens = list(workers.map(lambda _: internal_token(values), range(16)))
    assert len(set(tokens)) == 1 and len(tokens[0]) >= 48
    assert internal_token(values) == tokens[0]


def test_model_limit_applies_inside_fanout_and_is_shared_with_citations():
    from lunar_ai.app import Context

    async def scenario():
        class MeasuringModel:
            label = "shared-model"

            def __init__(self):
                self.active = self.peak = 0

            async def complete(self, messages):
                self.active += 1
                self.peak = max(self.peak, self.active)
                try:
                    await asyncio.sleep(0.01)
                    return "done"
                finally:
                    self.active -= 1

        model = MeasuringModel()
        settings = Settings(
            environ={"LUNAR_AI_TOKEN": TOKEN, "SEARCH_MODEL_CONCURRENCY": "2"},
            env_file=Path("missing-test.env"),
        )
        context = Context(settings, overrides={"models": {"search": model}})
        async with context.capacity:
            result = await asyncio.gather(
                *(context.model("search").complete([]) for _ in range(12))
            )
        assert result == ["done"] * 12 and model.peak == 2
        assert context.model("search").label == "shared-model"
        assert context.model("search") is context.model("search")
        assert model.active == 0

    asyncio.run(scenario())
