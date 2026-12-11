"""HTTP boundary, middleware and error envelopes."""

from fastapi import FastAPI

from lunar_api.api.studio import chat, consolidation, retrieval


def register_routes(app: FastAPI) -> None:
    app.include_router(retrieval.router)
    app.include_router(chat.router)
    app.include_router(consolidation.router)
