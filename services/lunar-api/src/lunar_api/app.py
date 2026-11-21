"""The platform's only production FastAPI application and resource lifecycle."""

from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError

from . import __version__
from .config import Settings
from .documents import module as documents_module
from .http import configure_http
from .loop.ai.agent import Agent
from .loop.ai.provider import Provider as LoopProvider
from .loop.api.application import create_resources as create_loop_resources
from .loop.core.protocol import ServiceError as LoopError
from .loop.core.protocol import error_response as loop_error
from .search.ai.provider import Provider as SearchProvider
from .search.api.application import create_resources as create_search_resources
from .search.core.protocol import ServiceError as SearchError
from .search.core.protocol import error_response as search_error
from .search.infrastructure.tools_client import ToolsClient
from .studio import module as studio_module
from .studio.api.handlers import register_exception_handlers


def create_app(settings: Settings | None = None, *, overrides: dict | None = None) -> FastAPI:
    settings = settings or Settings()
    overrides = dict(overrides or {})
    search_provider = overrides.get("search_provider") or SearchProvider(settings.search_config)
    loop_ai = overrides.get("loop_ai") or Agent(LoopProvider(settings.loop_config))
    tools_client = overrides.get("tools_client") or ToolsClient(url=settings.tools_mcp_url)
    resources = {}

    class StudioExecutor:
        async def catalog(self):
            return await resources["studio"].executor.catalog()

        async def execute(self, body):
            return await resources["studio"].executor.execute(body)

    async def snapshot_sink(snapshot):
        sink = overrides.get("studio_snapshot_sink") or resources["loop"].ingest_snapshot
        return await sink(snapshot)

    search = create_search_resources(
        settings.paths["search"],
        provider=search_provider,
        tools_client=tools_client,
        repository=overrides.get("search_repository"),
    )
    loop = create_loop_resources(
        settings.paths["loop"],
        ai=loop_ai,
        search_runtime=search,
        evaluation_executor=StudioExecutor(),
        store=overrides.get("loop_store"),
        evaluation_client=overrides.get("evaluation_client"),
    )
    resources["loop"] = loop
    search.event_sink = loop.record_legal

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
                    snapshot_sink=snapshot_sink,
                    provider=overrides.get("studio_provider"),
                    retrieval=overrides.get("studio_retrieval"),
                    chat_service=overrides.get("studio_chat_service"),
                    run_store=overrides.get("studio_run_store"),
                )
            )
            resources["studio"] = studio
            app.state.studio = studio
            await stack.enter_async_context(search.lifespan())
            await stack.enter_async_context(loop.lifespan())
            yield

    app = FastAPI(title="Lunar Agent Platform API", version=__version__, lifespan=lifespan)
    app.state.settings = settings
    app.state.search, app.state.loop = search, loop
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
    app.add_exception_handler(LoopError, loop_error)
    documents_module.install(app)
    studio_module.install(app)
    app.include_router(search.router)
    app.include_router(loop.router)

    @app.get("/health", tags=["platform"])
    async def health():
        return {
            "service": "lunar-api",
            "status": "ok",
            "version": __version__,
            "modules": ["documents", "studio", "search", "loop"],
        }

    return app
