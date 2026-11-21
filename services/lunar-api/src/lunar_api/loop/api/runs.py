"""Execution observation is separate from domain-specific improvement APIs."""

from fastapi import APIRouter

from lunar_api.loop.execution.contracts import application as validate_application


def runs_router(repository):
    router = APIRouter()

    @router.get("/api/rsi/runs")
    async def listing(application: str | None = None):
        return {"items": repository.listing(validate_application(application) if application is not None else None)}

    @router.get("/api/rsi/runs/{identifier}")
    async def detail(identifier: str, application: str = "studio"):
        return repository.detail(identifier, validate_application(application))

    return router
