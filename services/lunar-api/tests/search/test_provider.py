"""API provider crosses an authenticated AI boundary; upstream transport lives in AI."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings

from lunar_api.common.errors import ServiceError
from lunar_api.integrations.search.provider import Provider

TOKEN = "test-internal-token-" + "x" * 32
CONFIG = {"AI_BASE_URL": "http://upstream.test/v1", "AI_MODEL": "controlled-model",
          "AI_API_KEY": "private-model-key", "AI_MAX_RETRIES": "5"}


async def fixture(handler, run):
    settings = Settings(environ={**CONFIG, "LUNAR_AI_TOKEN": TOKEN},
                        env_file=Path("missing-isolated-test.env"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as upstream:
        app = create_app(settings, overrides={"http_client": upstream})
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app)
        ) as http:
            sdk = AIClient("http://ai.test", TOKEN, client=http)
            await run(Provider(CONFIG, ai_client=sdk))


def test_remote_complete_and_stream_preserve_model_wire_and_public_metadata():
    calls = []
    def upstream(request):
        calls.append(json.loads(request.content))
        assert str(request.url) == "http://upstream.test/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer private-model-key"
        if calls[-1]["stream"]:
            return httpx.Response(200, text=(
                'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
            ), headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "complete"}}]})

    async def run(provider):
        assert await provider.complete([]) == "complete"
        assert [chunk async for chunk in provider.stream([])] == ["partial"]
        assert provider.public()["model"] == "controlled-model"
        assert "private-model-key" not in str(vars(provider))
    asyncio.run(fixture(upstream, run))
    assert len(calls) == 2


def test_api_never_sends_model_endpoint_or_credentials_in_rpc():
    async def scenario():
        def internal(request):
            body = json.loads(request.content)
            assert str(request.url) == "http://ai.test/internal/execute"
            assert request.headers["x-lunar-ai-token"] == TOKEN
            assert body == {"operation": "model.complete", "payload": {
                "role": "search", "messages": [{"role": "user", "content": "hello"}]}}
            assert "private-model-key" not in request.content.decode()
            assert "upstream.test" not in request.content.decode()
            return httpx.Response(200, json={"result": {"text": "done"}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(internal)) as http:
            provider = Provider(CONFIG, ai_client=AIClient("http://ai.test", TOKEN, client=http))
            assert await provider.complete([{"role": "user", "content": "hello"}]) == "done"
    asyncio.run(scenario())


def test_upstream_errors_and_incomplete_streams_remain_safe_failures():
    calls = []
    def failed(request):
        calls.append(request)
        return httpx.Response(503, text="SECRET upstream response")

    async def run(provider):
        with pytest.raises(ServiceError) as caught:
            await provider.complete([])
        assert caught.value.status == 502
        assert "SECRET" not in caught.value.message
    asyncio.run(fixture(failed, run))
    assert len(calls) == 1  # Search intentionally does not inherit Studio retries.

    def incomplete(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=(
            'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
        ))
    async def stream(provider):
        with pytest.raises(ServiceError) as caught:
            [part async for part in provider.stream([])]
        assert caught.value.status == 502
        assert "提前结束" in caught.value.message
    asyncio.run(fixture(incomplete, stream))


class WaitingStream(httpx.AsyncByteStream):
    def __init__(self):
        self.entered, self.closed = asyncio.Event(), False

    async def __aiter__(self):
        try:
            yield b'{"type":"delta","text":"partial"}\n'
            self.entered.set()
            await asyncio.Event().wait()
        finally:
            self.closed = True

    async def aclose(self):
        self.closed = True


def test_client_cancellation_and_early_close_release_internal_stream():
    async def scenario():
        stream = WaitingStream()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:
            httpx.Response(200, stream=stream))) as http:
            provider = Provider(CONFIG, ai_client=AIClient("http://ai.test", TOKEN, client=http))
            seen = []
            async def consume():
                async for part in provider.stream([]):
                    seen.append(part)
            task = asyncio.create_task(consume())
            await asyncio.wait_for(stream.entered.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert seen == ["partial"] and stream.closed
        early = WaitingStream()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request:
            httpx.Response(200, stream=early))) as http:
            provider = Provider(CONFIG, ai_client=AIClient("http://ai.test", TOKEN, client=http))
            iterator = provider.stream([])
            assert await anext(iterator) == "partial"
            await iterator.aclose()
            assert early.closed
    asyncio.run(scenario())


def test_ai_outage_is_service_unavailable_and_explicit_empty_config_stays_unconfigured():
    async def scenario():
        async def offline(request):
            raise httpx.ConnectError("private transport message", request=request)
        async with httpx.AsyncClient(transport=httpx.MockTransport(offline)) as http:
            provider = Provider({}, ai_client=AIClient("http://ai.test", TOKEN, client=http))
            assert provider.public()["configured"] is False
            with pytest.raises(ServiceError) as caught:
                await provider.complete([])
            assert caught.value.status == 503
            assert "private" not in caught.value.message
    asyncio.run(scenario())
