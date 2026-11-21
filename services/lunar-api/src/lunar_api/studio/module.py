"""Studio routes and resource lifecycle; the root app owns the process."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

from .api.routes import chat, consolidation
from .api.routes import retrieval as retrieval_routes
from .infrastructure.embeddings import CachedEmbeddings
from .infrastructure.gateway import GatewayClient
from .infrastructure.local_chat import LocalChatStore
from .infrastructure.qdrant import QdrantVectorStore
from .infrastructure.runs import RunStore
from .infrastructure.storage import RetrievalStorage
from .services.chat.service import ChatService
from .services.evaluations import LocalExecutor
from .services.execution import StudioExecution, deliver_runs
from .services.gateway.provider import GatewayProvider, UnconfiguredProvider
from .services.retrieval import HybridRetrieval
from .services.uploads import UploadManager


def install(app):
    app.include_router(retrieval_routes.router)
    app.include_router(chat.router)
    app.include_router(consolidation.router)


@asynccontextmanager
async def resources(
    settings,
    documents,
    http_client,
    *,
    snapshot_sink=None,
    provider=None,
    retrieval=None,
    chat_service=None,
    run_store=None,
):
    runs = run_store or RunStore(settings.data_dir / "runs.sqlite3")
    await asyncio.to_thread(runs.interrupt_running)
    if retrieval is None and settings.retrieval_provider == "qdrant":
        storage = await asyncio.to_thread(RetrievalStorage, settings.data_dir / "retrieval.db")
        retrieval = HybridRetrieval(
            CachedEmbeddings(settings, http_client, storage),
            QdrantVectorStore(settings, http_client),
            storage,
            settings.embedding_namespace,
        )
    module = SimpleNamespace(
        runs=runs,
        execution=StudioExecution(runs),
        provider=provider
        or (
            GatewayProvider(GatewayClient(settings, http_client))
            if settings.ai_provider == "gateway"
            else UnconfiguredProvider()
        ),
        chat=chat_service or ChatService(LocalChatStore(documents.store)),
        settings=settings,
        evaluation_http=http_client,
        retrieval=retrieval,
        uploads=UploadManager(retrieval),
        executor=LocalExecutor(settings, http_client),
    )

    async def deliver():
        while True:
            try:
                await deliver_runs(runs, snapshot_sink)
            except Exception:
                # A transient local database failure must not terminate delivery.
                pass
            await asyncio.sleep(3)

    delivery = asyncio.create_task(deliver()) if snapshot_sink is not None else None
    try:
        yield module
    finally:
        if delivery is not None:
            delivery.cancel()
            await asyncio.gather(delivery, return_exceptions=True)
        await module.uploads.close()
