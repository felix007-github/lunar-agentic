"""Focused Documents test factory; requires an explicit, isolated directory."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lunar_api.storage.database import PostgresDatabase

from ..api.documents import register_health_route, register_routes
from . import __version__
from .storage import Store


def create_app(data_dir: str | Path, *, database: PostgresDatabase) -> FastAPI:
    app = FastAPI(
        title="lunar-agent API",
        version=__version__,
        summary="Upload PDFs/HTML, pair them into review cases, download files.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.documents = SimpleNamespace(store=Store(data_dir, database=database))

    register_health_route(app)
    register_routes(app)

    return app
