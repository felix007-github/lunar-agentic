"""Document resources for the single business application."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

from lunar_api.common.blocking import run_blocking
from lunar_api.repositories.documents.store import Store
from lunar_api.storage.database import PostgresDatabase


@asynccontextmanager
async def resources(data_dir, *, database: PostgresDatabase, store=None):
    yield SimpleNamespace(
        store=store if store is not None else await run_blocking(Store, data_dir, database=database)
    )
