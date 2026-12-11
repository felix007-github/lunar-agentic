"""HTTP routes for the Documents module."""

from fastapi import FastAPI

from lunar_api import __version__
from lunar_api.api.documents import chat as chat_messages
from lunar_api.api.documents import files
from lunar_api.api.documents import reviews as review_cases


def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


def register_health_route(app: FastAPI) -> None:
    app.add_api_route("/health", health, tags=["meta"], methods=["GET"])


def register_routes(app: FastAPI) -> None:
    app.include_router(files.router)
    app.include_router(review_cases.router)
    app.include_router(chat_messages.router)
