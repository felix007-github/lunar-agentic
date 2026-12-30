"""Post-commit invalidations for the platform's shared Dashboard."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Literal

import psycopg
from psycopg import sql

from lunar_api.common.blocking import run_blocking
from lunar_api.storage.database import DBConnection, PostgresDatabase

Change = Literal["assignment", "resolution", "access"]
_CHANGES = ("assignment", "resolution", "access")
_HEARTBEAT_SECONDS = 20
_logger = logging.getLogger(__name__)


def _channel(platform_prefix: str) -> str:
    # Platform prefixes are validated, with at most 40 ASCII characters.
    return f"lunar_risk_reminders_{platform_prefix}"


def publish_reminder_change(db: DBConnection, platform_prefix: str, change: Change) -> None:
    # PostgreSQL delivers the notification only when the caller's transaction commits.
    db.execute("SELECT pg_notify(?, ?)", (_channel(platform_prefix), change))


class RiskReminderEvents:
    """One LISTEN connection per platform process, independent of browser count."""

    def __init__(self, database: PostgresDatabase):
        self._database = database
        self._connected = asyncio.Event()
        self._subscribers: dict[asyncio.Event, set[str]] = {}

    @asynccontextmanager
    async def lifespan(self):
        task = asyncio.create_task(self._listen())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _wake(self, change: str) -> None:
        # Coalesce bursts for slow clients without losing different kinds of changes.
        for changed, pending in self._subscribers.items():
            pending.add(change)
            changed.set()

    async def _listen(self) -> None:
        channel = _channel(self._database.schema_prefix)
        command = sql.SQL("LISTEN {}").format(sql.Identifier(channel))
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(
                    self._database.dsn, autocommit=True, connect_timeout=5
                ) as connection:
                    await connection.execute(command)
                    self._connected.set()
                    async for notice in connection.notifies():
                        if notice.payload in _CHANGES:
                            self._wake(notice.payload)
            except psycopg.Error:
                _logger.warning("Risk reminder listener disconnected; reconnecting.")
            finally:
                self._connected.clear()
                # End streams so reconnecting clients can re-read any missed changes.
                self._wake("restart")
            await asyncio.sleep(2)

    async def stream(self, active: Callable[[], bool]):
        changed = asyncio.Event()
        pending: set[str] = set()
        try:
            try:
                await asyncio.wait_for(self._connected.wait(), timeout=5)
            except TimeoutError:
                return
            # The listener may have disconnected before this waiter resumed.
            if not self._connected.is_set():
                return
            self._subscribers[changed] = pending
            if not await run_blocking(active) or "restart" in pending:
                return
            yield "event: ready\ndata: {}\n\n"
            while True:
                try:
                    await asyncio.wait_for(changed.wait(), _HEARTBEAT_SECONDS)
                except TimeoutError:
                    pass
                if not await run_blocking(active) or "restart" in pending:
                    return
                changed.clear()
                changes = tuple(pending)
                pending.clear()
                if not changes:
                    yield ": keep-alive\n\n"
                for change in changes:
                    yield f"event: change\ndata: {change}\n\n"
        except psycopg.Error:
            _logger.warning("Risk reminder session check failed; ending stream.")
        finally:
            self._subscribers.pop(changed, None)
