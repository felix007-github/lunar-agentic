"""FastAPI application factory."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .config import settings
from .routers import chat_messages, files, review_cases
from .storage import Store


def create_app(data_dir: str | None = None) -> FastAPI:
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

    app.state.store = Store(data_dir or settings.data_dir)

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    app.include_router(files.router)
    app.include_router(review_cases.router)
    app.include_router(chat_messages.router)

    return app


app = create_app()
