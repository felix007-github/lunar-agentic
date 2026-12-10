"""Search resource assembly and lifecycle."""

import asyncio
from contextlib import asynccontextmanager

from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks, LimitedProvider
from lunar_api.storage.database import PostgresDatabase

from .ai.provider import Provider
from .infrastructure.tools_client import ToolsClient
from .ports import ConversationCommands, DocumentReader
from .services.agent import SearchAgent
from .services.service import SearchService
from .storage.checkpoints import PostgresCheckpointTarget
from .storage.repository import Repository


def create_resources(
    *,
    database: PostgresDatabase,
    conversations: ConversationCommands,
    locks: ConversationLocks,
    repository=None,
    provider=None,
    tools_client=None,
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
    tools_client = tools_client or ToolsClient()
    agent = SearchAgent(
        PostgresCheckpointTarget(database.dsn, database.schema_name("checkpoints")),
        tools_client=tools_client,
    )
    return SearchService(
        repository,
        provider,
        agent,
        tools_client,
        locks,
        conversations,
        document_reader,
        capacity,
    )


@asynccontextmanager
async def lifespan(resources):
    await run_blocking(resources.repository.interrupt_chat_turns)
    yield resources
