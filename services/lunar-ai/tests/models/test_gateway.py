import asyncio
import json
from dataclasses import replace

import httpx
import pytest

from lunar_ai.integrations.models import (
    GatewayConfig,
    GatewayError,
    OpenAICompatibleClient,
    ResponsePolicy,
    parse_content,
)

TEXT = ResponsePolicy(100_000, "codepoints", False, "none_or_stop", True, True, False)
STUDIO = ResponsePolicy(
    2_000_000,
    "utf16",
    True,
    "any",
    False,
    False,
    True,
    flush_partial_event=False,
    reject_nonstop_finish=False,
    total_timeout=True,
)


def config(**values):
    return replace(
        GatewayConfig("http://gateway.test/private-path/v1", "private-key", "test-model", 2, 0),
        **values,
    )


def content(text="hello", finish=None):
    return {"choices": [{"message": {"content": text}, "finish_reason": finish}]}


def sse(frames, *, final_blank=True):
    lines = [
        "data: " + (json.dumps(frame) if not isinstance(frame, str) else frame) for frame in frames
    ]
    return "\n\n".join(lines) + ("\n\n" if final_blank else "")


def delta(text=None, finish=None, index=0):
    choice = {"delta": {"content": text}, "finish_reason": finish}
    if index is not None:
        choice["index"] = index
    return {"choices": [choice]}


def test_actual_wire_and_injected_client_ownership():
    async def scenario():
        requests = []

        def handler(request):
            requests.append(request)
            body = json.loads(request.content)
            assert str(request.url) == "http://gateway.test/private-path/v1/chat/completions"
            assert request.headers["authorization"] == "Bearer private-key"
            assert body["model"] == "test-model" and body["messages"] == [
                {"role": "user", "content": "hi"}
            ]
            assert body["stream"] is False
            return httpx.Response(200, json=content())

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async with OpenAICompatibleClient(config(), TEXT, client=client) as gateway:
                assert await gateway.complete([{"role": "user", "content": "hi"}]) == "hello"
            assert not client.is_closed
        assert len(requests) == 1

    asyncio.run(scenario())


def test_owned_client_is_closed_and_config_repr_hides_credentials():
    async def scenario():
        async with OpenAICompatibleClient(config(), TEXT) as gateway:
            assert not gateway.client.is_closed
        assert gateway.client.is_closed

    asyncio.run(scenario())
    assert "private-key" not in repr(config())


@pytest.mark.parametrize("cancel", [False, True])
def test_owned_client_closes_after_failure_and_external_cancellation(monkeypatch, cancel):
    async def scenario():
        started, closed = asyncio.Event(), []

        async def handler(request):
            started.set()
            if cancel:
                await asyncio.Event().wait()
            raise httpx.ReadError("private-key response detail")

        actual = httpx.AsyncClient

        def factory(**kwargs):
            client = actual(transport=httpx.MockTransport(handler), **kwargs)
            closed.append(client)
            return client

        monkeypatch.setattr("lunar_ai.integrations.models.client.httpx.AsyncClient", factory)

        async def work():
            async with OpenAICompatibleClient(config(), TEXT) as gateway:
                return await gateway.complete([])

        task = asyncio.create_task(work())
        await asyncio.wait_for(started.wait(), 1)
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(GatewayError):
                await task
        assert len(closed) == 1 and closed[0].is_closed

    asyncio.run(scenario())


@pytest.mark.parametrize("finish", [None, "stop", "length", "content_filter"])
def test_explicit_complete_finish_and_empty_policies(finish):
    assert parse_content(content("", finish), STUDIO) == ""
    if finish in (None, "stop"):
        assert parse_content(content("hello", finish), TEXT) == "hello"
    else:
        with pytest.raises(GatewayError) as failure:
            parse_content(content("hello", finish), TEXT)
        assert failure.value.kind == "incomplete"
    with pytest.raises(GatewayError):
        parse_content(content("  ", finish), TEXT)


@pytest.mark.parametrize("value", [None, [], {}, {"choices": []}, content(None), content(12)])
def test_invalid_response_shapes_are_safe_typed_errors(value):
    with pytest.raises(GatewayError) as failure:
        parse_content(value, TEXT)
    assert failure.value.category == "response" and failure.value.kind == "invalid-content"


def test_response_limits_measure_utf16_and_codepoints_explicitly():
    assert parse_content(content("😀😀"), replace(TEXT, max_characters=2)) == "😀😀"
    with pytest.raises(GatewayError) as failure:
        parse_content(content("😀😀"), replace(STUDIO, max_characters=3))
    assert failure.value.kind == "too-large"


@pytest.mark.parametrize(
    "status,retries,expected",
    [(503, 2, 3), (429, 1, 2), (408, 1, 2), (409, 1, 2), (401, 2, 1), (403, 0, 1)],
)
def test_http_retry_budget_and_safe_error(status, retries, expected, monkeypatch):
    async def no_delay(_seconds):
        pass

    monkeypatch.setattr("lunar_ai.integrations.models.client.asyncio.sleep", no_delay)

    async def scenario():
        requests = []

        def handler(request):
            requests.append(request)
            return httpx.Response(status, text="private-key private-path upstream-body")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(GatewayError) as failure:
                await OpenAICompatibleClient(
                    config(max_retries=retries), TEXT, client=http
                ).complete([])
        assert len(requests) == expected
        error = failure.value
        assert error.category == "http" and error.http_status == status
        assert "private" not in str(error) and "private" not in repr(error)

    asyncio.run(scenario())


def test_transport_errors_do_not_expose_original_exception(monkeypatch):
    async def no_delay(_seconds):
        pass

    monkeypatch.setattr("lunar_ai.integrations.models.client.asyncio.sleep", no_delay)

    async def scenario():
        calls = []

        def handler(request):
            calls.append(request)
            raise httpx.ConnectError("private-key http://private-url.test/secret", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(GatewayError) as failure:
                await OpenAICompatibleClient(config(max_retries=1), TEXT, client=http).complete([])
        assert len(calls) == 2 and failure.value.category == "transport"
        assert "private" not in str(failure.value) and failure.value.__suppress_context__

    asyncio.run(scenario())


@pytest.mark.parametrize("fallback", [True, False])
def test_stream_json_fallback_is_explicit(fallback):
    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=content()))
        ) as http:
            gateway = OpenAICompatibleClient(
                config(), replace(TEXT, json_fallback=fallback), client=http
            )
            if fallback:
                assert [part async for part in gateway.stream([])] == ["hello"]
            else:
                with pytest.raises(GatewayError) as failure:
                    _ = [part async for part in gateway.stream([])]
                assert failure.value.kind == "incomplete"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "policy,missing,expected",
    [(TEXT, True, "hello"), (STUDIO, False, "hello"), (STUDIO, True, None)],
)
def test_sse_choice_indices_and_multiline(policy, missing, expected):
    async def scenario():
        index = None if missing else 0
        wire = sse(
            [
                delta("ignored", index=1),
                delta("hello", index=index),
                delta(finish="stop", index=index),
                "[DONE]",
            ]
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, text=wire, headers={"Content-Type": "text/event-stream"}
                )
            )
        ) as http:
            gateway = OpenAICompatibleClient(config(), policy, client=http)
            if expected is None:
                with pytest.raises(GatewayError):
                    _ = [part async for part in gateway.stream([])]
            else:
                assert "".join([part async for part in gateway.stream([])]) == expected

    asyncio.run(scenario())


@pytest.mark.parametrize("policy,accepted", [(TEXT, True), (STUDIO, False)])
def test_sse_eof_event_policy(policy, accepted):
    async def scenario():
        wire = sse([delta("hello", finish="stop")], final_blank=False)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, text=wire, headers={"content-type": "text/event-stream"}
                )
            )
        ) as http:
            stream = OpenAICompatibleClient(config(), policy, client=http).stream([])
            if accepted:
                assert [part async for part in stream] == ["hello"]
            else:
                with pytest.raises(GatewayError):
                    _ = [part async for part in stream]

    asyncio.run(scenario())


@pytest.mark.parametrize("policy,accepted", [(TEXT, False), (STUDIO, True)])
def test_empty_stream_policy_still_requires_stop(policy, accepted):
    async def scenario():
        wire = sse([delta(finish="stop"), "[DONE]"])
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, text=wire, headers={"content-type": "text/event-stream"}
                )
            )
        ) as http:
            stream = OpenAICompatibleClient(config(), policy, client=http).stream([])
            if accepted:
                assert [part async for part in stream] == []
            else:
                with pytest.raises(GatewayError):
                    _ = [part async for part in stream]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "wire,kind",
    [
        (sse([delta("partial"), "[DONE]"]), "incomplete"),
        (sse([delta("partial", finish="length")]), "incomplete"),
        (sse([{"error": {"message": "private-upstream"}}]), "stream-error"),
        ("data: {broken-json}\n\n", "invalid-content"),
        (sse([delta("abcd")]), "too-large"),
    ],
)
def test_stream_failure_categories_and_no_retries_after_connect(wire, kind):
    async def scenario():
        calls = []

        def handler(request):
            calls.append(request)
            return httpx.Response(200, text=wire, headers={"content-type": "text/event-stream"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(GatewayError) as failure:
                _ = [
                    part
                    async for part in OpenAICompatibleClient(
                        config(max_retries=2),
                        replace(TEXT, max_characters=3 if kind == "too-large" else 1000),
                        client=http,
                    ).stream([])
                ]
        assert failure.value.kind == kind and len(calls) == 1
        assert "private-upstream" not in str(failure.value)

    asyncio.run(scenario())


def test_stream_retries_only_before_successful_connection(monkeypatch):
    async def no_delay(_seconds):
        pass

    monkeypatch.setattr("lunar_ai.integrations.models.client.asyncio.sleep", no_delay)

    class Broken(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield sse([delta("hello")]).encode()
            raise httpx.ReadError("private-key transport detail")

    async def scenario():
        calls = []

        def handler(request):
            calls.append(request)
            if len(calls) == 1:
                return httpx.Response(503)
            return httpx.Response(
                200, stream=Broken(), headers={"content-type": "text/event-stream"}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            gateway = OpenAICompatibleClient(config(max_retries=3), TEXT, client=http)
            output = []
            with pytest.raises(GatewayError) as failure:
                async for part in gateway.stream([]):
                    output.append(part)
            assert output == ["hello"] and failure.value.category == "transport"
        assert len(calls) == 2

    asyncio.run(scenario())


def test_stream_failure_after_finish_does_not_retry():
    async def scenario():
        calls = []

        class Broken(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield sse([delta("hello", finish="stop")]).encode()
                raise httpx.ReadError("private-key transport detail")

        def handler(request):
            calls.append(request)
            return httpx.Response(
                200, stream=Broken(), headers={"content-type": "text/event-stream"}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            with pytest.raises(GatewayError) as failure:
                _ = [
                    part
                    async for part in OpenAICompatibleClient(
                        config(max_retries=2), TEXT, client=http
                    ).stream([])
                ]
            assert failure.value.category == "transport"
        assert len(calls) == 1

    asyncio.run(scenario())


def test_stream_callback_deadline_closes_body_without_cancelling_consumer():
    async def scenario():
        closed, calls = [], []

        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield sse([delta("hello"), delta(finish="stop"), "[DONE]"]).encode()

            async def aclose(self):
                closed.append(True)

        def handler(request):
            calls.append(request)
            return httpx.Response(200, stream=Body(), headers={"content-type": "text/event-stream"})

        async def on_delta(_text):
            await asyncio.sleep(1)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            gateway = OpenAICompatibleClient(
                config(timeout_seconds=0.02, max_retries=2), STUDIO, client=http
            )
            with pytest.raises(GatewayError) as failure:
                _ = [part async for part in gateway.stream([], on_delta=on_delta)]
            assert failure.value.category == "transport"
            assert asyncio.current_task().cancelling() == 0
            assert not http.is_closed
        assert len(calls) == len(closed) == 1

    asyncio.run(scenario())


def test_stream_yield_has_no_active_timeout_scope_in_the_consumer():
    async def scenario():
        wire = sse([delta("hello"), delta(finish="stop"), "[DONE]"])
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200, text=wire, headers={"content-type": "text/event-stream"}
                )
            )
        ) as http:
            gateway = OpenAICompatibleClient(config(timeout_seconds=0.01), STUDIO, client=http)
            stream = gateway.stream([])
            assert await anext(stream) == "hello"
            await asyncio.sleep(0.03)
            assert asyncio.current_task().cancelling() == 0
            await stream.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("stream", [False, True])
def test_true_task_cancel_is_not_wrapped_or_retried(stream):
    async def scenario():
        started, cancelled = asyncio.Event(), asyncio.Event()
        calls = []

        async def handler(request):
            calls.append(request)
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            gateway = OpenAICompatibleClient(config(max_retries=3), TEXT, client=http)

            async def invoke():
                if stream:
                    return [part async for part in gateway.stream([])]
                return await gateway.complete([])

            task = asyncio.create_task(invoke())
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert cancelled.is_set() and len(calls) == 1

    asyncio.run(scenario())


def test_total_attempt_deadline_is_policy_not_a_hidden_global_default():
    async def scenario(total_timeout):
        async def handler(request):
            await asyncio.sleep(0.03)
            return httpx.Response(200, json=content())

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            gateway = OpenAICompatibleClient(
                config(timeout_seconds=0.01),
                replace(TEXT, total_timeout=total_timeout),
                client=http,
            )
            if total_timeout:
                with pytest.raises(GatewayError) as failure:
                    await gateway.complete([])
                assert failure.value.category == "transport"
            else:
                assert await gateway.complete([]) == "hello"

    asyncio.run(scenario(True))
    asyncio.run(scenario(False))


@pytest.mark.parametrize(
    "endpoint",
    [
        "file:///secret",
        "http://user:private@host.test/v1",
        "https://host.test/v1?key=private",
        "https://host.test/v1#private",
    ],
)
def test_unsafe_endpoints_are_rejected_without_echo(endpoint):
    with pytest.raises(ValueError) as failure:
        config(endpoint=endpoint)
    assert "private" not in str(failure.value)


def test_unconfigured_request_does_not_attempt_http():
    async def scenario():
        def forbidden(request):
            raise AssertionError("Unconfigured transport cannot attempt HTTP")

        async with httpx.AsyncClient(transport=httpx.MockTransport(forbidden)) as http:
            with pytest.raises(GatewayError) as failure:
                await OpenAICompatibleClient(config(endpoint=""), TEXT, client=http).complete([])
            assert failure.value.category == "unconfigured"

    asyncio.run(scenario())
