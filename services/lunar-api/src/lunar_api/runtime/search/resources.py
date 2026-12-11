"""Search resource assembly and lifecycle."""

import asyncio
from contextlib import asynccontextmanager

from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks, LimitedProvider
from lunar_api.storage.database import PostgresDatabase

from lunar_api.integrations.search.provider import Provider
from lunar_api.integrations.search.ports import ConversationCommands, DocumentReader
from lunar_api.services.search.service import SearchService
from lunar_api.repositories.search.repository import Repository


def create_resources(
    *,
    database: PostgresDatabase,
    conversations: ConversationCommands,
    locks: ConversationLocks,
    repository=None,
    provider=None,
    document_reader: DocumentReader | None = None,
    model_concurrency=2,
    model_capacity=None,
):
    if type(model_concurrency) is not int or not 1 <= model_concurrency <= 64:
        raise ValueError("Model concurrency must be between 1 and 64.")
    capacity = model_capacity if model_capacity is not None else asyncio.Semaphore(model_concurrency)
    repository = repository or Repository(database)
    if repository.database is not database:
        raise ValueError("Search resources must share one PostgreSQL database.")
    provider = LimitedProvider(provider or Provider(), capacity)
    return SearchService(
        repository,
        provider,
        locks,
        conversations,
        document_reader,
        capacity,
    )


@asynccontextmanager
async def lifespan(resources):
    await run_blocking(resources.repository.interrupt_chat_turns)
    yield resources
