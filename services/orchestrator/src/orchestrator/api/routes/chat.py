import re
from typing import Annotated

from fastapi import APIRouter, Path, Query, Request

from ...core.errors import ServiceError
from ...core.text import units
from ...schemas.contracts import validate
from ...services.chat.workflow import run_chat
from ..dependencies import JsonBody
from ..streams import run_connected, sse_response

router = APIRouter(prefix="/api/ai-editor", tags=["chat"])
DocumentId = Annotated[str, Path(min_length=1, max_length=200)]
TurnId = Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]


def invalid_chat():
    return ServiceError(400, "invalid-chat-request", "聊天请求格式无效。")


@router.get("/documents/{document_id}/messages")
async def history(
    document_id: DocumentId, request: Request, before: Annotated[int | None, Query(ge=1)] = None
):
    return await request.app.state.chat.list(document_id, before)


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
    return await request.app.state.chat.begin(document_id, turn_id, instruction)


@router.post("/documents/{document_id}/turns/{turn_id}/outcome")
async def outcome(document_id: DocumentId, turn_id: TurnId, request: Request, body: JsonBody):
    if not isinstance(body, dict):
        raise invalid_chat()
    status = body.get("outcome")
    allowed = {
        "accepted": {"outcome", "proposalId", "nodeReferences"},
        "rejected": {"outcome", "proposalId"},
        "stopped": {"outcome"},
        "error": {"outcome", "message"},
    }
    if not isinstance(status, str) or status not in allowed or not set(body) <= allowed[status]:
        raise invalid_chat()
    if status in ("accepted", "rejected") and (
        not isinstance(body.get("proposalId"), str) or not 1 <= units(body["proposalId"]) <= 200
    ):
        raise invalid_chat()
    if "message" in body and (
        not isinstance(body["message"], str) or not 1 <= units(body["message"]) <= 10000
    ):
        raise invalid_chat()
    if "nodeReferences" in body:
        references = body["nodeReferences"]
        if not isinstance(references, list) or len(references) > 100:
            raise invalid_chat()
        for item in references:
            validate("node_reference", item, code="invalid-chat-request")
    return await request.app.state.chat.report(document_id, turn_id, body)


@router.post("/chat")
async def respond(request: Request, body: JsonBody):
    body = validate("edit_request", body)
    turn = request.headers.get("x-chat-turn-id")
    if turn is not None and not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", turn):
        raise invalid_chat()

    async def work(emit=None):
        return await run_chat(body, turn, request.app.state.chat, request.app.state.provider, emit)

    if any(
        value.strip().split(";")[0].lower() == "text/event-stream"
        for value in request.headers.get("accept", "").split(",")
    ):
        return sse_response(work, body["requestId"])
    return await run_connected(request, work())
