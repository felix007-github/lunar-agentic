"""Focused Search test factory. Production composition lives in lunar_api.app."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from lunar_api.api.search import register_routes
from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks
from lunar_api.common.errors import ServiceError, error_response
from lunar_api.api.http import configure_http

from lunar_api.repositories.search.repository import Repository
from lunar_api.runtime.search.resources import create_resources
from lunar_api.runtime.search.resources import lifespan as module_lifespan


class LocalConversations:
    def __init__(self, repository: Repository, locks: ConversationLocks):
        self.repository = repository
        self.locks = locks

    async def rename(self, identifier: str, title: str) -> dict:
        async with self.locks.hold(identifier):
            return await run_blocking(self.repository.rename_conversation, identifier, title)

    async def delete(self, identifier: str) -> None:
        async with self.locks.hold(identifier):
            await run_blocking(self.repository.delete_conversation, identifier)


def create_app(repository, provider=None):
    locks = ConversationLocks()
    resources = create_resources(
        database=repository.database,
        repository=repository,
        provider=provider,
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
