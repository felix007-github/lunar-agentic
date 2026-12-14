"""Stream edit lease changes and renewal results."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from math import inf

import psycopg
from psycopg import sql

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError

_CHANNEL = "lunar_review_edit_lease"
_KEEPALIVE_SECONDS = 15
_STREAM_SECONDS = 60
_HOLD_PULSE_SECONDS = 10
_logger = logging.getLogger(__name__)


def lease_topic(database, html_document_id: str) -> str:
    return f"{database.schema_prefix}:{html_document_id}"


def publish_lease_change(conn, html_document_id: str) -> None:
    # PostgreSQL emits NOTIFY only if the enclosing lease transaction commits.
    conn.execute("SELECT pg_notify(?, ?)", (_CHANNEL, lease_topic(conn.database, html_document_id)))


@dataclass(frozen=True)
class EditLeaseWatch:
    topic: str
    remaining_seconds: Callable[[], float | None]


async def hold_edit_lease(pulse: Callable[[], bool]):
    """Renew a bound lock while its authenticated HTTP response is connected."""
    loop = asyncio.get_running_loop()
    start = pulse_at = loop.time()
    while True:
        elapsed_ms = int((pulse_at - start) * 1000)
        try:
            held = await run_blocking(pulse)
        except (psycopg.Error, OSError, ServiceError):
            _logger.warning("Edit lease hold pulse failed; requesting a reconnect.")
            yield "event: reconnect\ndata: {}\n\n"
            return
        if not held:
            yield "event: lost\ndata: {}\n\n"
            return
        yield f'event: renewed\ndata: {{"elapsed_ms":{elapsed_ms}}}\n\n'
        await asyncio.sleep(_HOLD_PULSE_SECONDS)
        pulse_at = loop.time()


class EditLeaseEvents:
    def __init__(self, dsn: str):
        self._dsn = dsn
        self._connected = asyncio.Event()
        self._subscriptions: dict[str, set[asyncio.Queue[str]]] = {}

    @asynccontextmanager
    async def lifespan(self):
        task = asyncio.create_task(self._listen())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _listen(self) -> None:
        command = sql.SQL("LISTEN {}").format(sql.Identifier(_CHANNEL))
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    self._dsn, autocommit=True, connect_timeout=5
                ) as connection:
                    await connection.execute(command)
                    self._connected.set()
                    async for notice in connection.notifies():
                        for queue in self._subscriptions.get(notice.payload, ()):
                            if queue.empty():
                                queue.put_nowait("change")
            except psycopg.Error:
                _logger.warning("Edit lease event listener disconnected; reconnecting.")
            finally:
                if self._connected.is_set():
                    self._connected.clear()
                    # End subscribed streams so their next ready frame rechecks any missed state.
                    for subscriptions in self._subscriptions.values():
                        for queue in subscriptions:
                            if not queue.empty():
                                queue.get_nowait()
                            queue.put_nowait("restart")
            await asyncio.sleep(2)

    async def stream(self, watch: EditLeaseWatch | None):
        loop = asyncio.get_running_loop()
        topic = watch.topic if watch is not None else None
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=1)

        async def read_expiry_deadline():
            if watch is None:
                return inf
            remaining = await run_blocking(watch.remaining_seconds)
            return inf if remaining is None else loop.time() + remaining

        if topic is not None:
            self._subscriptions.setdefault(topic, set()).add(queue)
        try:
            if topic is not None:
                try:
                    await asyncio.wait_for(self._connected.wait(), timeout=5)
                except TimeoutError:
                    return
            expiry = await read_expiry_deadline()
            ready = '{"tracksExpiry":true}' if watch is not None else "{}"
            yield f"event: ready\ndata: {ready}\n\n"
            deadline = loop.time() + _STREAM_SECONDS
            keepalive = loop.time() + _KEEPALIVE_SECONDS
            while (now := loop.time()) < deadline:
                if now >= expiry:
                    # Renewals don't send NOTIFY. Only ask the database again at the
                    # last known expiry, and schedule its new deadline if still live.
                    expiry = await read_expiry_deadline()
                    if expiry == inf and queue.empty():
                        yield "event: change\ndata: {}\n\n"
                        keepalive = loop.time() + _KEEPALIVE_SECONDS
                if loop.time() >= keepalive:
                    yield ": keep-alive\n\n"
                    keepalive = loop.time() + _KEEPALIVE_SECONDS
                try:
                    event = await asyncio.wait_for(
                        queue.get(), min(deadline, keepalive, expiry) - loop.time()
                    )
                except TimeoutError:
                    continue
                if event == "restart":
                    return
                yield "event: change\ndata: {}\n\n"
                expiry = await read_expiry_deadline()
                keepalive = loop.time() + _KEEPALIVE_SECONDS
        except psycopg.Error:
            _logger.warning("Edit lease expiry check failed; ending event stream.")
        finally:
            if topic is not None:
                subscriptions = self._subscriptions[topic]
                subscriptions.remove(queue)
                if not subscriptions:
                    del self._subscriptions[topic]
