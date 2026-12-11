"""Real TCP callers and an upstream server exercise cancellation across both sockets."""

import asyncio
import socket
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings
from lunar_ai.errors import AIServiceError

TOKEN = "tcp-internal-token-" + "x" * 32


@asynccontextmanager
async def server(app):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    listener.setblocking(False)
    port = listener.getsockname()[1]
    worker = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            log_level="critical",
            access_log=False,
            timeout_graceful_shutdown=1,
        )
    )
    task = asyncio.create_task(worker.serve(sockets=[listener]))
    try:
        async with asyncio.timeout(5):
            while not worker.started:
                if task.done():
                    await task
                await asyncio.sleep(0.01)
        yield f"http://127.0.0.1:{port}"
    finally:
        worker.should_exit = True
        try:
            await asyncio.wait_for(task, 5)
        except TimeoutError:
            worker.force_exit = True
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        listener.close()


def settings(endpoint):
    return Settings(
        environ={
            "LUNAR_AI_TOKEN": TOKEN,
            "LUNAR_AI_CONCURRENCY": "1",
            "SEARCH_MODEL_CONCURRENCY": "1",
            "AI_GATEWAY_ENDPOINT": endpoint + "/v1",
            "AI_MODEL": "tcp-model",
            "AI_API_KEY": "never-log-private-key",
        },
        env_file=Path("missing-isolated-test.env"),
    )


def test_completed_requests_and_safe_errors_over_real_tcp():
    async def scenario():
        upstream = FastAPI()

        @upstream.post("/v1/chat/completions")
        async def complete():
            return {"choices": [{"message": {"content": "finished"}}]}

        async def fail(payload, context):
            raise RuntimeError("private-upstream-and-key")

        async with server(upstream) as endpoint:
            app = create_app(settings(endpoint), overrides={"operations": {"test.fail": fail}})
            async with server(app) as address:
                sdk = AIClient(address, TOKEN, timeout=5)
                for _ in range(3):
                    assert await sdk.call("model.complete", {"role": "search", "messages": []}) == {
                        "text": "finished"
                    }
                with pytest.raises(AIServiceError) as caught:
                    await sdk.call("test.fail", {})
                assert caught.value.status == 500
                assert caught.value.code == "ai-execution-failed"
                assert "private" not in str(caught.value)
                assert app.state.context.capacity._value == 1
                assert app.state.context.model_capacities["search"]._value == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("termination", ["cancel", "timeout"])
def test_disconnected_fanout_cancels_upstream_tcp_and_releases_all_capacities(termination):
    async def scenario():
        upstream = FastAPI()
        upstream_started = asyncio.Event()
        upstream_disconnected = asyncio.Event()
        fanout_cancelled = asyncio.Event()

        @upstream.post("/v1/chat/completions")
        async def complete(request: Request):
            body = await request.json()
            if body["messages"]:
                return {"choices": [{"message": {"content": "ready"}}]}
            upstream_started.set()
            while (await request.receive())["type"] != "http.disconnect":
                pass
            upstream_disconnected.set()
            return JSONResponse({"cancelled": True}, status_code=499)

        async def fanout(payload, context):
            try:
                async with asyncio.TaskGroup() as tasks:
                    for _ in range(3):
                        tasks.create_task(context.model("search").complete([]))
            finally:
                fanout_cancelled.set()

        async with server(upstream) as endpoint:
            app = create_app(settings(endpoint), overrides={"operations": {"test.fanout": fanout}})
            async with server(app) as address:
                sdk = AIClient(address, TOKEN, timeout=0.2 if termination == "timeout" else 5)
                pending = asyncio.create_task(sdk.call("test.fanout", {}))
                await asyncio.wait_for(upstream_started.wait(), 3)
                if termination == "cancel":
                    pending.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await pending
                else:
                    with pytest.raises(AIServiceError) as caught:
                        await pending
                    assert caught.value.code == "ai-unavailable"
                await asyncio.wait_for(fanout_cancelled.wait(), 3)
                await asyncio.wait_for(upstream_disconnected.wait(), 3)
                sdk = AIClient(address, TOKEN, timeout=5)
                assert await sdk.call(
                    "model.complete",
                    {"role": "search", "messages": [{"role": "user", "content": "next"}]},
                ) == {"text": "ready"}
                assert app.state.context.capacity._value == 1
                assert app.state.context.model_capacities["search"]._value == 1
                assert not app.state.context.model_capacities["search"]._waiters

    asyncio.run(scenario())


def test_service_shutdown_cancels_operation_children_and_releases_capacity():
    async def scenario():
        entered, released = asyncio.Event(), asyncio.Event()

        async def hold(payload, context):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                released.set()

        app = create_app(
            settings("http://127.0.0.1:9"), overrides={"operations": {"test.hold": hold}}
        )
        async with server(app) as address:
            pending = asyncio.create_task(AIClient(address, TOKEN, timeout=5).call("test.hold", {}))
            await asyncio.wait_for(entered.wait(), 3)
        with pytest.raises(AIServiceError):
            await pending
        await asyncio.wait_for(released.wait(), 3)
        assert app.state.context.capacity._value == 1

    asyncio.run(scenario())


def test_disconnect_while_waiting_for_operation_capacity_removes_queued_task():
    async def scenario():
        entered, released = asyncio.Event(), asyncio.Event()
        upstream = FastAPI()

        class ObservedSemaphore(asyncio.Semaphore):
            def __init__(self):
                super().__init__(1)
                self.queued, self.unqueued = asyncio.Event(), asyncio.Event()

            async def acquire(self):
                waited = self.locked()
                if waited:
                    self.queued.set()
                try:
                    return await super().acquire()
                finally:
                    if waited:
                        self.unqueued.set()

        async def hold(payload, context):
            entered.set()
            try:
                await asyncio.Event().wait()
            finally:
                released.set()

        async def quick(payload, context):
            return {"ok": True}

        async with server(upstream) as endpoint:
            app = create_app(
                settings(endpoint),
                overrides={
                    "operations": {
                        "test.hold": hold,
                        "test.quick": quick,
                    }
                },
            )
            capacity = app.state.context.capacity = ObservedSemaphore()
            async with server(app) as address:
                sdk = AIClient(address, TOKEN, timeout=5)
                active = asyncio.create_task(sdk.call("test.hold", {}))
                await asyncio.wait_for(entered.wait(), 3)
                queued = asyncio.create_task(sdk.call("test.quick", {}))
                await asyncio.wait_for(capacity.queued.wait(), 3)
                queued.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await queued
                await asyncio.wait_for(capacity.unqueued.wait(), 3)
                assert not capacity._waiters
                active.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await active
                await asyncio.wait_for(released.wait(), 3)
                assert await sdk.call("test.quick", {}) == {"ok": True}
                assert app.state.context.capacity._value == 1

    asyncio.run(scenario())
