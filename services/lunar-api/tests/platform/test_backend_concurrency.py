"""The event loop stays responsive and ownership lasts until sync writes finish."""

import asyncio
import threading
from contextvars import ContextVar

import pytest

from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks, LimitedProvider
from lunar_api.common.errors import ServiceError


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@pytest.mark.anyio
async def test_storage_submits_before_yielding_with_an_isolated_request_context(monkeypatch):
    owner = ContextVar("owner")
    owner.set("caller")
    caller_thread = threading.get_ident()
    loop = asyncio.get_running_loop()
    submit = loop.run_in_executor
    events = []

    def record_submission(*args):
        events.append("submit")
        return submit(*args)

    def read(key, *, suffix):
        assert threading.get_ident() != caller_thread
        value = owner.get()
        owner.set("worker")
        return value, key, suffix

    monkeypatch.setattr(loop, "run_in_executor", record_submission)
    loop.call_soon(events.append, "next callback")
    assert await run_blocking(read, "item", suffix=1) == ("caller", "item", 1)
    assert events == ["submit", "next callback"]
    assert owner.get() == "caller"


@pytest.mark.anyio
async def test_cancellation_waits_for_storage_and_keeps_only_its_conversation_reserved():
    entered, release = threading.Event(), threading.Event()
    committed = []
    locks = ConversationLocks()

    def write():
        entered.set()
        assert release.wait(3)
        committed.append("saved")

    async def work():
        async with locks.hold("first"):
            await run_blocking(write)

    task = asyncio.create_task(work())
    try:
        assert await asyncio.to_thread(entered.wait, 1)
        task.cancel()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(task), 0.02)
        async with locks.hold("other"):
            assert locks.locked("first")
        with pytest.raises(ServiceError):
            async with locks.hold("first"):
                pytest.fail("The cancelled write is still running")
    finally:
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert committed == ["saved"]
    async with locks.hold("first"):
        pass
    assert not locks.locked()


@pytest.mark.anyio
async def test_model_capacity_is_shared_without_serializing_every_conversation():
    release, two_started = asyncio.Event(), asyncio.Event()

    class Provider:
        active = 0
        maximum = 0

        async def complete(self, messages):
            self.active += 1
            self.maximum = max(self.maximum, self.active)
            if self.active == 2:
                two_started.set()
            try:
                await release.wait()
                return messages
            finally:
                self.active -= 1

    provider = Provider()
    limited = LimitedProvider(provider, asyncio.Semaphore(2))
    pending = [asyncio.create_task(limited.complete(index)) for index in range(4)]
    try:
        await asyncio.wait_for(two_started.wait(), 1)
        assert provider.active == 2
    finally:
        release.set()
        assert await asyncio.gather(*pending) == list(range(4))
    assert provider.maximum == 2


@pytest.mark.anyio
async def test_closing_stream_releases_model_capacity_for_another_call():
    closed = asyncio.Event()

    class Provider:
        async def stream(self, _messages):
            try:
                yield "first"
                await asyncio.Event().wait()
            finally:
                closed.set()

        async def complete(self, _messages):
            return "next"

    limited = LimitedProvider(Provider(), asyncio.Semaphore(1))
    stream = limited.stream([])
    assert await anext(stream) == "first"
    pending = asyncio.create_task(limited.complete([]))
    await asyncio.sleep(0)
    assert not pending.done()
    await stream.aclose()
    assert closed.is_set()
    assert await asyncio.wait_for(pending, 1) == "next"


@pytest.mark.anyio
async def test_search_provider_uses_the_configured_model_capacity(tmp_path):
    from lunar_api.config import Settings
    from tests.factories import create_app

    entered, release = asyncio.Event(), asyncio.Event()

    class Provider:
        endpoint = "http://test-model"
        active = 0
        maximum = 0

        def public(self):
            return {"configured": True, "model": "test"}

        async def complete(self, messages):
            self.active += 1
            self.maximum = max(self.maximum, self.active)
            entered.set()
            try:
                await release.wait()
                return messages
            finally:
                self.active -= 1

    provider = Provider()
    app = create_app(
        Settings(data_dir=tmp_path, env_file=None, environ={"SEARCH_MODEL_CONCURRENCY": "1"}),
        overrides={"search_provider": provider},
    )
    async with app.router.lifespan_context(app):
        first = asyncio.create_task(app.state.search.provider.complete("search"))
        await asyncio.wait_for(entered.wait(), 1)
        second = asyncio.create_task(app.state.search.provider.complete("follow-up"))
        await asyncio.sleep(0)
        assert provider.active == 1
        release.set()
        assert await asyncio.gather(first, second) == ["search", "follow-up"]
        assert provider.maximum == 1


@pytest.mark.anyio
async def test_disconnected_full_stream_does_not_wait_to_enqueue_a_cleanup_error():
    from lunar_api.api.search.stream import chat_response

    blocked, cleaned = asyncio.Event(), asyncio.Event()

    class Worker:
        async def execute(self, *_args, emit, **_kwargs):
            try:
                for index in range(40):
                    if index == 33:
                        blocked.set()
                    await emit("delta", {"text": str(index)})
            except asyncio.CancelledError:
                cleaned.set()
                raise RuntimeError("Injected storage cleanup failure") from None

    locks = ConversationLocks()
    async with locks.hold("chat") as lease:
        response = await chat_response(Worker(), "chat", "message", "request", lease=lease)
    iterator = response.body_iterator
    await anext(iterator)
    await asyncio.wait_for(blocked.wait(), 1)
    await asyncio.wait_for(iterator.aclose(), 1)
    assert cleaned.is_set()
    assert not locks.locked("chat")
