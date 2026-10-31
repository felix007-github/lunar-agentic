from fastapi import APIRouter, Request

from ... import __version__

router = APIRouter(tags=["meta"])


@router.get("/health")
async def health(request: Request):
    return {
        "status": "ok",
        "service": "wukong-redline-orchestrator",
        "version": __version__,
        "retrieval": getattr(request.app.state.retrieval, "id", "unconfigured"),
        "provider": request.app.state.provider.id,
        "protocolVersion": "lunar-ai-edit/v1",
        "migrationPhase": "complete",
        "chatAvailable": request.app.state.provider.id != "unconfigured",
    }
