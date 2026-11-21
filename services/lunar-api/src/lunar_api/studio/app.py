"""Focused Studio test factory. Production composition lives in lunar_api.app."""

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..documents.module import resources as document_resources
from .api.handlers import register_exception_handlers
from .api.limits import RequestSizeLimit
from .api.routes import evaluations, health
from .core.config import Settings
from .module import install, resources


def create_app(
    settings=None,
    retrieval=None,
    provider=None,
    chat_service=None,
    run_store=None,
    *,
    document_store=None,
    snapshot_sink=None,
):
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app):
        async with (
            httpx.AsyncClient() as client,
            document_resources(settings.data_dir / "documents", store=document_store) as documents,
            resources(
                settings,
                documents,
                client,
                provider=provider,
                retrieval=retrieval,
                chat_service=chat_service,
                run_store=run_store,
                snapshot_sink=snapshot_sink,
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
    install(app)
    app.include_router(health.router)
    # The root application injects LocalExecutor directly; these routes exercise
    # the frozen wire validation in module tests and are never installed there.
    app.include_router(evaluations.router)
    return app
