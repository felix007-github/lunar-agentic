"""Public account and authenticated user-management HTTP endpoints."""

from fastapi import FastAPI

from .routes import router


def register_routes(app: FastAPI) -> None:
    app.include_router(router)


__all__ = ["register_routes", "router"]
