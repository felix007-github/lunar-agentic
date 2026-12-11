from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from lunar_api.api.studio.dependencies import JsonBody, RetrievalDependency, require_retrieval
from lunar_api.api.studio.streams import event_frame, run_connected
from lunar_api.schemas.studio.contracts import validate
from lunar_api.schemas.studio.retrieval import (
    IndexRequest,
    IndexResponse,
    SearchRequest,
    SearchResponse,
)

router = APIRouter(prefix="/api/ai-editor/retrieval", tags=["retrieval"])


@router.post("/index", response_model=IndexResponse)
async def index(body: IndexRequest, request: Request, service: RetrievalDependency):
    return await run_connected(request, require_retrieval(service).index(body))


@router.post("/search", response_model=SearchResponse, response_model_exclude_none=True)
async def search(body: SearchRequest, request: Request, service: RetrievalDependency):
    return await run_connected(request, require_retrieval(service).search(body))


@router.post("/index/start")
async def start(request: Request, body: JsonBody):
    return request.app.state.studio.uploads.start(
        validate("upload_start", body, code="invalid-retrieval-request")
    )


@router.post("/index/{upload_id}/batch")
async def batch(upload_id: str, request: Request, body: JsonBody):
    return request.app.state.studio.uploads.append(
        upload_id, validate("upload_batch", body, code="invalid-retrieval-request")
    )


@router.post("/index/{upload_id}/commit")
async def commit(upload_id: str, request: Request, body: JsonBody):
    validate("upload_commit", body, code="invalid-retrieval-request")
    return await run_connected(request, request.app.state.studio.uploads.commit(upload_id))


@router.get("/index/{upload_id}/events")
async def events(upload_id: str, request: Request):
    manager = request.app.state.studio.uploads

    async def stream():
        from lunar_api.common.studio.errors import ServiceError

        try:
            async for snapshot in manager.events(upload_id):
                yield (
                    event_frame("progress", snapshot)
                    if snapshot is not None
                    else ": keep-alive\n\n"
                )
        except ServiceError as error:
            yield event_frame("error", {"status": error.status, "message": error.message})

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )
