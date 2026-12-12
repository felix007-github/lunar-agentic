"""Studio resource lifecycle; the root app owns the process."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

from lunar_api.common.blocking import run_blocking
from lunar_api.integrations.studio.provider import GatewayProvider, UnconfiguredProvider
from lunar_api.integrations.studio.retrieval import RemoteRetrieval
from lunar_api.repositories.studio.chat import LocalChatStore
from lunar_api.repositories.studio.retrieval import RetrievalStorage
from lunar_api.repositories.studio.runs import RunStore
from lunar_api.services.studio.chat import ChatService
from lunar_api.services.studio.execution import StudioExecution
from lunar_api.services.studio.uploads import UploadManager
from lunar_api.storage.database import PostgresDatabase


@asynccontextmanager
async def resources(
    settings,
    documents,
    *,
    database: PostgresDatabase,
    provider=None,
    retrieval=None,
    chat_service=None,
    run_store=None,
    ai_client=None,
):
    runs = run_store or await run_blocking(RunStore, database)
    await run_blocking(runs.interrupt_running)
    if retrieval is None and settings.retrieval_provider == "qdrant":
        storage = await run_blocking(RetrievalStorage, database)
        retrieval = RemoteRetrieval(storage, settings.qdrant_collection, client=ai_client)
    module = SimpleNamespace(
        runs=runs,
        execution=StudioExecution(runs),
        provider=provider
        or (
            GatewayProvider(ai_client)
            if settings.ai_provider == "gateway"
            else UnconfiguredProvider()
        ),
        chat=chat_service or ChatService(LocalChatStore(documents.store)),
        settings=settings,
        retrieval=retrieval,
        uploads=UploadManager(retrieval),
    )

    try:
        yield module
    finally:
        await module.uploads.close()
