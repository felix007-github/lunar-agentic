"""Search HTTP routes and streaming responses."""

from fastapi import FastAPI

from lunar_api.api.search.routes import router


def register_routes(app: FastAPI) -> None:
    app.include_router(router)
