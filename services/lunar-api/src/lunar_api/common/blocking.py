"""Run synchronous storage work without releasing its owner on cancellation."""

import asyncio
from collections.abc import Callable
from contextvars import copy_context
from functools import partial

from anyio import CancelScope


async def run_blocking[**P, T](function: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    # Submit before yielding, with the same request context isolation as asyncio.to_thread.
    call = partial(copy_context().run, function, *args, **kwargs)
    future = asyncio.get_running_loop().run_in_executor(None, call)
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        # A database transaction cannot be cancelled half-way through in its thread.
        # Keep the caller's conversation lease until commit/rollback has finished.
        with CancelScope(shield=True):
            while not future.done():
                try:
                    await asyncio.shield(future)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
        if not future.cancelled():
            future.exception()
        raise
