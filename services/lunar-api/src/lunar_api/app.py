"""The platform's only production FastAPI application and resource lifecycle."""

from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import __version__
from .api.routes import register_routes
from .api.studio.handlers import register_exception_handlers
from .citations.reader import CitationDocumentReader
from .citations.repository import CitationRepository
from .citations.service import CitationService
from .common.blocking import run_blocking
from .common.concurrency import ConversationLocks
from .common.errors import ServiceError as SearchError
from .common.errors import error_response as search_error
from .config import Settings
from .conversation_service import ConversationService
from .documents import module as documents_module
from .http import configure_http
from .library import LibraryService
from .search import module as search_module
from .search.ai.provider import Provider as SearchProvider
from .search.infrastructure.tools_client import ToolsClient
from .search.storage.repository import Repository as SearchRepository
from .shared_library import SharedLibraryCatalog
from .storage.database import PostgresDatabase
from .studio import module as studio_module


def create_user_app(
    settings: Settings | None = None,
    *,
    database: PostgresDatabase | None = None,
    overrides: dict | None = None,
    model_capacity=None,
) -> FastAPI:
    """Compose one user's business resources; the root authenticates before dispatch."""
    settings = settings or Settings()
    if not settings.database_url and database is None and (overrides or {}).get("database") is None:
        raise ValueError("DATABASE_URL is required to start the PostgreSQL application.")
    overrides = dict(overrides or {})
    database = database or overrides.get("database")
    own_database = database is None and bool(settings.database_url)
    if own_database:
        database = PostgresDatabase(settings.database_url, settings.database_schema_prefix)
    try:
        database.bind_file_root(settings.paths["documents"])
        search_provider = overrides.get("search_provider") or SearchProvider(settings.search_config)
        tools_client = overrides.get("tools_client") or ToolsClient(url=settings.tools_mcp_url)
        citation_repository = CitationRepository(database)
        search_repository = overrides.get("search_repository") or SearchRepository(database)
        conversation_locks = ConversationLocks()
        conversations = ConversationService(
            search_repository, citation_repository, locks=conversation_locks
        )
        search = search_module.create_resources(
            provider=search_provider,
            tools_client=tools_client,
            repository=search_repository,
            conversations=conversations,
            locks=conversation_locks,
            document_reader=CitationDocumentReader(citation_repository),
            model_concurrency=settings.search_model_concurrency,
            model_capacity=model_capacity,
            database=database,
        )
    except BaseException:
        if own_database:
            database.close()
        raise

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            if own_database:
                stack.push_async_callback(run_blocking, database.close)
            documents = await stack.enter_async_context(
                documents_module.resources(
                    settings.paths["documents"],
                    store=overrides.get("documents_store"),
                    database=database,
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
                    database=database,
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
            app.state.library = await run_blocking(LibraryService, documents.store, tools_client)
            await stack.enter_async_context(search_module.lifespan(search))
            yield

    app = FastAPI(title="Lunar Agent Platform API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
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
    register_routes(app)

    return app


def create_app(settings: Settings | None = None, *, overrides: dict | None = None) -> FastAPI:
    """Public platform entry; business data is reachable only through an authenticated tenant."""
    from .api.auth import register_routes as register_auth_routes
    from .auth import AuthService
    from .auth.middleware import AuthenticationMiddleware
    from .tenancy import TenantApplications

    settings = settings or Settings()
    overrides = dict(overrides or {})
    database = overrides.get("database")
    if database is None and not settings.database_url:
        raise ValueError("DATABASE_URL is required to start the PostgreSQL application.")
    own_database = database is None
    if own_database:
        database = PostgresDatabase(settings.database_url, settings.database_schema_prefix)
    try:
        auth = AuthService(
            database,
            session_hours=settings.auth_session_hours,
            cookie_secure=settings.auth_cookie_secure,
        )
        shared_library = SharedLibraryCatalog(
            settings, database, tools_client=overrides.get("tools_client")
        )
        tenants = TenantApplications(
            settings, database, overrides=overrides, shared_library=shared_library
        )
    except BaseException:
        if own_database:
            database.close()
        raise

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as stack:
            if own_database:
                stack.push_async_callback(run_blocking, database.close)
            stack.push_async_callback(run_blocking, shared_library.close)
            if settings.auth_local_admin:
                await run_blocking(auth.ensure_local_admin)
            await stack.enter_async_context(tenants.lifespan())
            yield

    app = FastAPI(title="Lunar Agent Platform API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
    app.state.auth = auth
    app.state.tenants = tenants
    app.state.shared_library = shared_library

    @app.exception_handler(RequestValidationError)
    async def invalid_auth_request(request, error):
        if request.url.path.startswith("/api/auth"):
            return JSONResponse({"error": "账号信息格式不正确，请检查后重试。"}, status_code=422)
        return await request_validation_exception_handler(request, error)

    app.add_exception_handler(SearchError, search_error)
    register_routes(app)
    register_auth_routes(app)
    app.add_middleware(
        AuthenticationMiddleware,
        auth=auth,
        tenants=tenants,
        origins=settings.origins,
    )
    configure_http(app, port=settings.port, origin=settings.origins[0], origins=settings.origins)
    return app
