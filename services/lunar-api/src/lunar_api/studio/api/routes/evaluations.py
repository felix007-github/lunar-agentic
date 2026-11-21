"""Local service-to-service evaluation boundary; never opens Studio documents."""

import ipaddress

from fastapi import APIRouter, Request

from ...core.errors import ServiceError
from ...services.evaluations import catalog, execute, preflight
from ..dependencies import JsonBody
from ..streams import run_connected

router = APIRouter(prefix="/internal/evaluations", tags=["internal evaluations"])


def require_internal(request):
    try:
        local = request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    if (
        not local
        or request.headers.get("x-agent-service") != "rsi-memory"
        or "origin" in request.headers
    ):
        raise ServiceError(403, "evaluation-forbidden", "Local RSI service access is required.")


@router.get("/catalog")
async def get_catalog(request: Request):
    require_internal(request)
    return catalog(request.app.state.studio.settings)


@router.post("/execute")
async def post_execute(request: Request, body: JsonBody):
    require_internal(request)
    settings = request.app.state.studio.settings
    model, identity = preflight(settings, body)
    return await run_connected(
        request, execute(settings, request.app.state.studio.evaluation_http, body, model, identity)
    )
