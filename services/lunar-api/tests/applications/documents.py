"""Focused Documents test factory; requires an explicit, isolated directory."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from lunar_api import __version__
from lunar_api.api.documents import register_routes
from lunar_api.repositories.documents.store import Store
from lunar_api.storage.database import PostgresDatabase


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

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    register_routes(app)

    return app
