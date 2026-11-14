"""Composition root: resources, middleware and router registration only."""

import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api.handlers import register_exception_handlers
from .api.limits import RequestSizeLimit
from .api.routes import chat, consolidation, health
from .api.routes import retrieval as retrieval_routes
from .core.config import Settings
from .infrastructure.core_chat import CoreChatStore
from .infrastructure.embeddings import CachedEmbeddings
from .infrastructure.gateway import GatewayClient
from .infrastructure.qdrant import QdrantVectorStore
from .infrastructure.storage import RetrievalStorage
from .services.chat.service import ChatService
from .services.gateway.provider import GatewayProvider, UnconfiguredProvider
from .services.retrieval import HybridRetrieval
from .services.uploads import UploadManager


def create_app(
    settings: Settings | None = None,
    retrieval: HybridRetrieval | None = None,
    provider=None,
    chat_service=None,
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient() as client:
            app.state.provider = provider or (
                GatewayProvider(GatewayClient(settings, client))
                if settings.ai_provider == "gateway"
                else UnconfiguredProvider()
            )
            app.state.chat = chat_service or ChatService(
                CoreChatStore(str(settings.core_service_base_url), client)
            )
            app.state.settings = settings
            app.state.retrieval = retrieval
            if retrieval is None and settings.retrieval_provider == "qdrant":
                storage = await asyncio.to_thread(
                    RetrievalStorage, settings.data_dir / "retrieval.db"
                )
                app.state.retrieval = HybridRetrieval(
                    CachedEmbeddings(settings, client, storage),
                    QdrantVectorStore(settings, client),
                    storage,
                    settings.embedding_namespace,
                )
            app.state.uploads = UploadManager(app.state.retrieval)
            try:
                yield
            finally:
                await app.state.uploads.close()

    app = FastAPI(title="lunar-agent Orchestrator", version=__version__, lifespan=lifespan)
    app.add_middleware(RequestSizeLimit)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "X-Chat-Turn-Id"],
    )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(retrieval_routes.router)
    app.include_router(chat.router)
    app.include_router(consolidation.router)
    return app
