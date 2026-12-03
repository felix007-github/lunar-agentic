"""Search resource assembly, lifecycle and route registration."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks, LimitedProvider

from .ai.provider import Provider
from .api.routes import router
from .infrastructure.tools_client import ToolsClient
from .ports import ConversationCommands, DocumentReader
from .services.agent import SearchAgent
from .services.service import SearchService
from .storage.repository import Repository


def create_resources(
    data_dir: Path,
    *,
    conversations: ConversationCommands,
    locks: ConversationLocks,
    repository=None,
    provider=None,
    tools_client=None,
    document_reader: DocumentReader | None = None,
    model_concurrency=2,
):
    if type(model_concurrency) is not int or not 1 <= model_concurrency <= 64:
        raise ValueError("Model concurrency must be between 1 and 64.")
    capacity = asyncio.Semaphore(model_concurrency)
    repository = repository or Repository(Path(data_dir) / "search.sqlite3")
    provider = LimitedProvider(provider or Provider(), capacity)
    tools_client = tools_client or ToolsClient()
    agent = SearchAgent(
        repository.path.with_name("checkpoints.sqlite3"),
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


def install(app):
    app.include_router(router)
