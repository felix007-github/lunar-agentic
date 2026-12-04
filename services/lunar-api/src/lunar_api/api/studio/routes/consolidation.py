from fastapi import APIRouter, Request

from lunar_api.studio.core.errors import ServiceError
from lunar_api.studio.core.text import units
from lunar_api.studio.schemas.contracts import validate

from ..dependencies import JsonBody
from ..streams import run_connected

router = APIRouter(prefix="/api/ai-editor", tags=["consolidation"])


@router.post("/consolidation/chat")
async def chat(request: Request, body: JsonBody):
    body = validate("consolidation_request", body, code="invalid-consolidation-chat-request")
    result = await run_connected(
        request, request.app.state.studio.provider.chat_consolidation(body)
    )
    if not isinstance(result.get("message"), str) or not result["message"].strip():
        raise ServiceError(
            502, "invalid-provider-response", "The AI provider returned an empty chat result."
        )
    if units(result["message"]) > 100000:
        raise ServiceError(
            502, "invalid-provider-response", "The AI provider returned an oversized chat result."
        )
    return result


@router.post("/validation")
async def validation(request: Request, body: JsonBody):
    body = validate("validation_request", body, code="invalid-validation-request")
    result = await run_connected(
        request, request.app.state.studio.provider.validate_consolidation(body)
    )
    return validate("validation_response", result, status=502, code="invalid-provider-response")
