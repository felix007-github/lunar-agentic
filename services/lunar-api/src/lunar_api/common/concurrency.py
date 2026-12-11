"""Event-loop-owned conversation leases and independent model-call capacity."""

import asyncio
from contextlib import aclosing, asynccontextmanager

from .errors import ServiceError


class ConversationLease:
    def __init__(self, owner, key, lock):
        self.owner, self.key, self.lock = owner, key, lock
        self.deferred = False
        self.released = False

    def release(self):
        if self.released:
            return
        self.released = True
        self.lock.release()
        if self.owner._locks.get(self.key) is self.lock:
            del self.owner._locks[self.key]


class ConversationLocks:
    def __init__(self):
        self._locks: dict[str, asyncio.Lock] = {}

    def locked(self, key: str | None = None) -> bool:
        return bool(self._locks) if key is None else key in self._locks

    @asynccontextmanager
    async def hold(self, key: str):
        lock = self._locks.setdefault(key, asyncio.Lock())
        if lock.locked():
            raise ServiceError(409, "当前对话正在处理中，请稍后重试。")
        try:
            await lock.acquire()
        except BaseException:
            if not lock.locked() and self._locks.get(key) is lock:
                del self._locks[key]
            raise
        lease = ConversationLease(self, key, lock)
        try:
            yield lease
        except BaseException:
            lease.release()
            raise
        finally:
            if not lease.deferred:
                lease.release()


class LimitedProvider:
    """Limit model calls, leaving unrelated conversation metadata available."""

    def __init__(self, provider, capacity: asyncio.Semaphore):
        self.provider, self.capacity = provider, capacity

    def __getattr__(self, name):
        value = getattr(self.provider, name)
        if name == "bind_ai":

            async def bind(*args, **kwargs):
                return LimitedProvider(await value(*args, **kwargs), self.capacity)

            return bind
        if name == "capability":

            async def limited(*args, **kwargs):
                async with self.capacity:
                    return await value(*args, **kwargs)

            return limited
        return value

    async def complete(self, messages):
        async with self.capacity:
            return await self.provider.complete(messages)

    async def stream(self, messages):
        async with self.capacity:
            stream = getattr(self.provider, "stream", None)
            if stream is None:
                yield await self.provider.complete(messages)
            else:
                async with aclosing(stream(messages)) as chunks:
                    async for chunk in chunks:
                        yield chunk
