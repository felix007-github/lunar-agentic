import asyncio
import json
from dataclasses import replace

import httpx
import pytest

from lunar_api.studio.core.config import Settings
from lunar_api.studio.core.errors import ServiceError
from lunar_api.studio.infrastructure import gateway as gateway_module
from lunar_api.studio.infrastructure.gateway import GatewayClient
from lunar_api.studio.services.gateway.stream_projection import MessageProjection


def config(**values):
    return Settings(
        _env_file=None,
        ai_provider="gateway",
        ai_gateway_endpoint="http://gateway.test/v1",
        ai_gateway_tenant_key="private-test-key",
        ai_model="model",
        ai_max_retries=1,
        **values,
    )


def test_gateway_json_and_streaming_wire_contract():
    async def scenario():
        def handler(request):
            body = json.loads(request.content)
            assert str(request.url) == "http://gateway.test/v1/chat/completions"
            assert request.headers["authorization"] == "Bearer private-test-key"
            if not body["stream"]:
                return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]})
            data = [
                {"choices": [{"index": 0, "delta": {"content": "hello"}, "finish_reason": None}]},
                {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            ]
            content = (
                "".join("data: " + json.dumps(value) + "\n\n" for value in data)
                + "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=content, headers={"content-type": "text/event-stream"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = GatewayClient(config(), http)
            assert await client.complete([{"role": "user", "content": "hi"}]) == "hello"
            deltas = []

            async def emit(value):
                deltas.append(value)

            assert await client.complete([], emit) == "hello"
            assert deltas == ["hello"]

    asyncio.run(scenario())


@pytest.mark.parametrize("status,attempts", [(503, 2), (429, 2), (401, 1)])
def test_gateway_retries_are_bounded_and_private(status, attempts):
    async def scenario():
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(status, text="private provider error")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(ServiceError) as failure:
                await GatewayClient(config(), http).complete([])
            assert len(calls) == attempts and "private" not in str(failure.value)

    asyncio.run(scenario())


def test_incomplete_stream_is_rejected():
    async def scenario():
        value = {
            "choices": [{"index": 0, "delta": {"content": "partial"}, "finish_reason": "length"}]
        }
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, text="data: " + json.dumps(value) + "\n\ndata: [DONE]\n\n"
                )
            )
        ) as http:

            async def emit(value):
                pass

            with pytest.raises(ServiceError):
                await GatewayClient(config(), http).complete([], emit)

    asyncio.run(scenario())


def test_studio_wrapper_preserves_empty_finish_and_utf16_policies(monkeypatch):
    monkeypatch.setattr(
        gateway_module, "STUDIO_POLICY", replace(gateway_module.STUDIO_POLICY, max_characters=3)
    )

    async def scenario():
        outputs = iter(["", "😀😀"])

        def handler(request):
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": next(outputs)},
                            "finish_reason": "length",
                        }
                    ]
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = GatewayClient(config(), http)
            assert await client.complete([]) == ""
            with pytest.raises(ServiceError) as failure:
                await client.complete([])
            assert failure.value.code == "invalid-provider-response"

    asyncio.run(scenario())


@pytest.mark.parametrize("mode", ["missing-index", "json-fallback", "empty-stop"])
def test_studio_stream_policy_is_explicit_and_never_retries_after_connect(mode):
    async def scenario():
        calls = []

        def handler(request):
            calls.append(request)
            if mode == "json-fallback":
                return httpx.Response(200, json={"choices": [{"message": {"content": "hello"}}]})
            choice = {"delta": {}, "finish_reason": "stop"}
            if mode != "missing-index":
                choice["index"] = 0
            return httpx.Response(200, text="data: " + json.dumps({"choices": [choice]}) + "\n\n")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = GatewayClient(config(), http)
            emitted = []

            async def emit(delta):
                emitted.append(delta)

            if mode == "empty-stop":
                assert await client.complete([], emit) == "" and emitted == []
            else:
                with pytest.raises(ServiceError) as failure:
                    await client.complete([], emit)
                assert failure.value.code == "invalid-provider-response"
        assert len(calls) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "value,plain,expected",
    [
        ('{"kind":"message","message":"Hi \\ud83d\\ude00"}', False, "Hi 😀"),
        ('{"message":"Hi","kind":"message"}', False, "Hi"),
        ('{"kind":"replace_selection","replacementText":"secret"}', True, ""),
        ('{"scope":"document","summary":"internal"}', False, ""),
        ("hello", True, "hello"),
        ("hello", False, ""),
    ],
)
def test_message_projection_never_emits_edit_fields(value, plain, expected):
    projection = MessageProjection(plain)
    assert "".join(projection.push(char) for char in value) == expected
