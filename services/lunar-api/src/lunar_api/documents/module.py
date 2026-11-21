"""Document routes and resources for the single business application."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from .routers import chat_messages, files, review_cases
from .storage import Store


def install(app):
    app.include_router(files.router)
    app.include_router(review_cases.router)
    app.include_router(chat_messages.router)


@asynccontextmanager
async def resources(data_dir, *, store=None):
    yield SimpleNamespace(
        store=store if store is not None else await asyncio.to_thread(Store, data_dir)
    )
