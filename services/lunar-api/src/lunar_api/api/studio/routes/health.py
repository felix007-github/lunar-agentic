from fastapi import APIRouter, Request

from lunar_api.studio import __version__

router = APIRouter(tags=["meta"])


@router.get("/health")
async def health(request: Request):
    return {
        "status": "ok",
        "service": "lunar-agent-orchestrator",
        "version": __version__,
        "retrieval": getattr(request.app.state.studio.retrieval, "id", "unconfigured"),
        "provider": request.app.state.studio.provider.id,
        "protocolVersion": "lunar-ai-edit/v1",
        "migrationPhase": "complete",
        "chatAvailable": request.app.state.studio.provider.id != "unconfigured",
    }
