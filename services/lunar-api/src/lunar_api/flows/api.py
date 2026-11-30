"""Query source journals directly; viewing flows never starts an execution."""

from fastapi import APIRouter, Request

from lunar_api.search.core.protocol import ServiceError

from .legal import legal_snapshot
from .records import record, summary

router = APIRouter(prefix="/api/flows", tags=["flows"])


def application_filter(application):
    if application not in (None, "studio", "legal-search"):
        raise ServiceError(400, "未知的应用名称。")


@router.get("/state")
def state(request: Request):
    return {
        "business": {
            "online": True,
            "conversations": request.app.state.search.repository.conversations(),
        }
    }


@router.get("/records")
def records(request: Request):
    return {"cases": [summary(item) for item in request.app.state.search.repository.executions()]}


@router.get("/records/{identifier}")
def record_detail(identifier: str, request: Request):
    return record(request.app.state.search.repository.execution(identifier))


@router.get("/runs")
def runs(request: Request, application: str | None = None):
    application_filter(application)
    items = request.app.state.studio.runs.list() if application in (None, "studio") else []
    if application in (None, "legal-search"):
        items.extend(
            legal_snapshot(item, item["id"], item["createdAt"])
            for item in request.app.state.search.repository.executions()
        )
    return {"items": sorted(items, key=lambda item: item["updatedAt"], reverse=True)}


@router.get("/runs/{identifier}")
def run_detail(identifier: str, request: Request, application: str):
    application_filter(application)
    if application == "studio":
        return request.app.state.studio.runs.get(identifier)
    item = request.app.state.search.repository.execution(identifier)
    return legal_snapshot(item, item["id"], item["createdAt"])
