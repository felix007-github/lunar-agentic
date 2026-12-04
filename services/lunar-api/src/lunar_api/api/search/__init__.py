"""Search HTTP routes and streaming responses."""

from fastapi import FastAPI

from .routes import router


def register_routes(app: FastAPI) -> None:
    app.include_router(router)
