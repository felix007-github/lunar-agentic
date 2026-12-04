"""Document resources for the single business application."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from .storage import Store


@asynccontextmanager
async def resources(data_dir, *, store=None):
    yield SimpleNamespace(
        store=store if store is not None else await asyncio.to_thread(Store, data_dir)
    )
