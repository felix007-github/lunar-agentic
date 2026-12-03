"""The platform's only production FastAPI application and resource lifecycle."""

from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError

from . import __version__
from .application.conversations import ConversationService
from .citations.api import router as citations_router
from .citations.reader import CitationDocumentReader
from .citations.repository import CitationRepository
from .citations.service import CitationService
from .common.blocking import run_blocking
from .common.concurrency import ConversationLocks
from .common.errors import ServiceError as SearchError
from .common.errors import error_response as search_error
from .config import Settings
from .documents import module as documents_module
from .flows.api import router as flows_router
from .http import configure_http
from .search import module as search_module
from .search.ai.provider import Provider as SearchProvider
from .search.infrastructure.tools_client import ToolsClient
from .search.storage.repository import Repository as SearchRepository
from .studio import module as studio_module
from .studio.api.handlers import register_exception_handlers


def create_app(settings: Settings | None = None, *, overrides: dict | None = None) -> FastAPI:
    settings = settings or Settings()
    overrides = dict(overrides or {})
    search_provider = overrides.get("search_provider") or SearchProvider(settings.search_config)
    tools_client = overrides.get("tools_client") or ToolsClient(url=settings.tools_mcp_url)
    citation_repository = CitationRepository(settings.paths["search"] / "citations.sqlite3")
    search_repository = overrides.get("search_repository") or SearchRepository(
        settings.paths["search"] / "search.sqlite3"
    )
    conversation_locks = ConversationLocks()
    conversations = ConversationService(
        search_repository, citation_repository, locks=conversation_locks
    )
    search = search_module.create_resources(
        settings.paths["search"],
        provider=search_provider,
        tools_client=tools_client,
        repository=search_repository,
        conversations=conversations,
        locks=conversation_locks,
        document_reader=CitationDocumentReader(citation_repository),
        model_concurrency=settings.search_model_concurrency,
    )

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            documents = await stack.enter_async_context(
                documents_module.resources(
                    settings.paths["documents"], store=overrides.get("documents_store")
                )
            )
            app.state.documents = documents
            client = await stack.enter_async_context(httpx.AsyncClient(follow_redirects=False))
            studio = await stack.enter_async_context(
                studio_module.resources(
                    settings.studio,
                    documents,
                    client,
                    provider=overrides.get("studio_provider"),
                    retrieval=overrides.get("studio_retrieval"),
                    chat_service=overrides.get("studio_chat_service"),
                    run_store=overrides.get("studio_run_store"),
                )
            )
            app.state.studio = studio
            app.state.citations = CitationService(
                citation_repository,
                search.limit_provider(overrides["citation_provider"])
                if overrides.get("citation_provider") is not None
                else search.provider,
            )
            await run_blocking(app.state.citations.repository.interrupt_running)
            for value in await run_blocking(app.state.citations.repository.finalize_legacy_results):
                if value.get("conversationId"):
                    try:
                        await conversations.sync_document(value["id"])
                    except SearchError as error:
                        if error.status != 404:
                            raise
            await stack.enter_async_context(search_module.lifespan(search))
            yield

    app = FastAPI(title="Lunar Agent Platform API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.search = search
    app.state.conversations = conversations
    configure_http(app, port=settings.port, origin=settings.origins[0], origins=settings.origins)
    register_exception_handlers(app)
    studio_validation = app.exception_handlers[RequestValidationError]

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        handler = (
            studio_validation
            if request.url.path.startswith("/api/ai-editor/")
            else request_validation_exception_handler
        )
        return await handler(request, error)

    app.add_exception_handler(SearchError, search_error)
    documents_module.install(app)
    studio_module.install(app)
    search_module.install(app)
    app.include_router(flows_router)
    app.include_router(citations_router)

    @app.get("/health", tags=["platform"])
    async def health():
        return {
            "service": "lunar-api",
            "status": "ok",
            "version": __version__,
            "modules": ["documents", "studio", "search", "citations"],
        }

    return app
