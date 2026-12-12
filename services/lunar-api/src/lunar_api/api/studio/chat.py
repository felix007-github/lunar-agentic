import re
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request, Response

from lunar_api.api.studio.dependencies import JsonBody
from lunar_api.api.studio.streams import run_connected, sse_response
from lunar_api.common.blocking import run_blocking
from lunar_api.common.studio.errors import ServiceError
from lunar_api.common.studio.text import units
from lunar_api.schemas.studio.contracts import validate

router = APIRouter(prefix="/api/ai-editor", tags=["chat"])
DocumentId = Annotated[str, Path(min_length=1, max_length=200)]
TurnId = Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]


def invalid_chat():
    return ServiceError(400, "invalid-chat-request", "聊天请求格式无效。")


@router.get("/documents/{document_id}/messages")
async def history(
    document_id: DocumentId, request: Request, before: Annotated[int | None, Query(ge=1)] = None
):
    studio = request.app.state.studio
    value = await studio.chat.list(document_id, before)
    return await run_blocking(studio.execution.decorate, document_id, value)


@router.put("/documents/{document_id}/turns/{turn_id}")
async def begin(document_id: DocumentId, turn_id: TurnId, request: Request, body: JsonBody):
    if (
        not isinstance(body, dict)
        or set(body) != {"instruction"}
        or not isinstance(body["instruction"], str)
    ):
        raise invalid_chat()
    instruction = body["instruction"].strip()
    if not instruction or units(instruction) > 100000:
        raise invalid_chat()
    studio = request.app.state.studio
    value = await studio.chat.begin(document_id, turn_id, instruction)
    await run_blocking(studio.runs.begin_turn, document_id, turn_id, instruction)
    return await run_blocking(studio.execution.decorate, document_id, value, turn_id)


@router.post("/documents/{document_id}/turns/{turn_id}/outcome")
async def outcome(document_id: DocumentId, turn_id: TurnId, request: Request, body: JsonBody):
    if not isinstance(body, dict):
        raise invalid_chat()
    status = body.get("outcome")
    allowed = {
        "accepted": {"outcome", "proposalId", "nodeReferences"},
        "rejected": {"outcome", "proposalId"},
        "obsolete": {"outcome", "proposalId", "reason"},
        "stopped": {"outcome"},
        "error": {"outcome", "message"},
    }
    if not isinstance(status, str) or status not in allowed or not set(body) <= allowed[status]:
        raise invalid_chat()
    if status in ("accepted", "rejected", "obsolete") and (
        not isinstance(body.get("proposalId"), str) or not 1 <= units(body["proposalId"]) <= 200
    ):
        raise invalid_chat()
    if "message" in body and (
        not isinstance(body["message"], str) or not 1 <= units(body["message"]) <= 10000
    ):
        raise invalid_chat()
    if "reason" in body and (
        not isinstance(body["reason"], str) or not 1 <= units(body["reason"]) <= 1000
    ):
        raise invalid_chat()
    if "nodeReferences" in body:
        references = body["nodeReferences"]
        if not isinstance(references, list) or len(references) > 100:
            raise invalid_chat()
        for item in references:
            validate("node_reference", item, code="invalid-chat-request")
    studio = request.app.state.studio
    identifier, done = await run_blocking(studio.runs.decision, document_id, turn_id, body)
    value = await studio.chat.report(document_id, turn_id, body)
    if not done:
        await run_blocking(studio.runs.finish_decision, identifier)
    return await run_blocking(studio.execution.decorate, document_id, value, turn_id)


@router.get("/runs")
async def runs(request: Request, documentId: Annotated[str | None, Query(max_length=256)] = None):
    return {"items": await run_blocking(request.app.state.studio.runs.list, documentId)}


@router.get("/runs/{identifier}")
async def run(identifier: str, request: Request):
    return await run_blocking(request.app.state.studio.runs.get, identifier)


@router.post("/chat")
async def respond(request: Request, response: Response, body: JsonBody):
    body = validate("edit_request", body)
    turn = request.headers.get("x-chat-turn-id")
    if turn is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", turn):
        raise invalid_chat()
    run_id = request.app.state.studio.runs.run_id(body["documentId"], turn, body["requestId"])
    claimed = request.headers.get("x-agent-run-id")
    if claimed is not None and claimed != run_id:
        raise ServiceError(409, "run-conflict", "执行编号与当前文档或对话轮次不一致。")

    async def work(emit=None):
        return await request.app.state.studio.execution.execute(
            body,
            turn,
            request.app.state.studio.chat,
            request.app.state.studio.provider,
            emit,
            claimed,
        )

    if any(
        value.strip().split(";")[0].lower() == "text/event-stream"
        for value in request.headers.get("accept", "").split(",")
    ):
        stream = sse_response(work, body["requestId"])
        stream.headers["X-Agent-Run-Id"] = run_id
        return stream
    response.headers["X-Agent-Run-Id"] = run_id
    return await run_connected(request, work())
