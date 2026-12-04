"""HTTP routes for the Documents module."""

from fastapi import FastAPI

from ...documents import __version__
from . import chat_messages, files, review_cases


def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


def register_health_route(app: FastAPI) -> None:
    app.add_api_route("/health", health, tags=["meta"], methods=["GET"])


def register_routes(app: FastAPI) -> None:
    app.include_router(files.router)
    app.include_router(review_cases.router)
    app.include_router(chat_messages.router)
