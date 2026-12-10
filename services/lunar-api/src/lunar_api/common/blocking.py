"""Run synchronous storage work without releasing its owner on cancellation."""

import asyncio
from collections.abc import Callable

from anyio import CancelScope


async def run_blocking[**P, T](function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # A database transaction cannot be cancelled half-way through in its thread.
        # Keep the caller's conversation lease until commit/rollback has finished.
        with CancelScope(shield=True):
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
        if not task.cancelled():
            task.exception()
        raise
