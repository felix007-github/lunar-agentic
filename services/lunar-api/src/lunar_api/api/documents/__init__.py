"""HTTP routes for the Documents module."""

from fastapi import FastAPI

from lunar_api.api.documents import chat, files, html


def register_routes(app: FastAPI) -> None:
    app.include_router(files.router)
    for router in (html.router, chat.router):
        app.include_router(router, prefix="/api/html-documents")
        app.include_router(router, prefix="/api/review-cases", include_in_schema=False)
