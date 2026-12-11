"""Focused Studio test factory. Production composition lives in lunar_api.app."""

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lunar_api.api.studio import health, register_routes
from lunar_api.api.studio.errors import register_exception_handlers
from lunar_api.common.limits import RequestSizeLimit
from lunar_api.runtime.documents.resources import resources as document_resources
from lunar_api.runtime.studio.resources import resources
from lunar_api.storage.database import PostgresDatabase


def create_app(
    settings,
    retrieval=None,
    provider=None,
    chat_service=None,
    run_store=None,
    *,
    database: PostgresDatabase,
    document_store=None,
):
    @asynccontextmanager
    async def lifespan(app):
        async with (
            httpx.AsyncClient() as client,
            document_resources(
                settings.data_dir / "documents", database=database, store=document_store
            ) as documents,
            resources(
                settings,
                documents,
                client,
                provider=provider,
                retrieval=retrieval,
                chat_service=chat_service,
                run_store=run_store,
                database=database,
            ) as studio,
        ):
            app.state.documents, app.state.studio = documents, studio
            yield

    app = FastAPI(title="Studio module tests", lifespan=lifespan)
    app.add_middleware(RequestSizeLimit)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.origins,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "X-Chat-Turn-Id", "X-Agent-Run-Id"],
        expose_headers=["X-Agent-Run-Id"],
    )
    register_exception_handlers(app)
    register_routes(app)
    app.include_router(health.router)
    return app
