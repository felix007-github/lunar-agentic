"""Public account and authenticated user-management HTTP endpoints."""

from fastapi import FastAPI

from lunar_api.api.auth.sessions import router


def register_routes(app: FastAPI) -> None:
    app.include_router(router)


__all__ = ["register_routes", "router"]
