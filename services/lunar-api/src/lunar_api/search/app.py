"""Focused Search test factory. Production composition lives in lunar_api.app."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from lunar_api.api.search import register_routes
from lunar_api.common.concurrency import ConversationLocks
from lunar_api.common.errors import ServiceError, error_response
from lunar_api.config import PROJECT_ROOT
from lunar_api.http import configure_http

from .module import create_resources
from .module import lifespan as module_lifespan
from .services.conversations import LocalConversations
from .storage.repository import Repository


def create_app(repository=None, provider=None, tools_client=None):
    directory = PROJECT_ROOT / ".data" / "search"
    repository = repository or Repository(directory / "search.sqlite3")
    locks = ConversationLocks()
    resources = create_resources(
        directory,
        repository=repository,
        provider=provider,
        tools_client=tools_client,
        locks=locks,
        conversations=LocalConversations(repository, locks),
    )

    @asynccontextmanager
    async def lifespan(app):
        async with module_lifespan(resources):
            yield

    app = FastAPI(lifespan=lifespan)
    app.state.search = resources
    app.add_exception_handler(ServiceError, error_response)
    register_routes(app)
    configure_http(app, port=4321)
    return app
