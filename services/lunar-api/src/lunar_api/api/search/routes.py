"""Assistant HTTP contracts; resources and adapters come from application state."""

import re

from fastapi import APIRouter, Request

from lunar_api.api.search.stream import chat_response
from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import read_body, required_text
from lunar_api.services.search import attachment as attachment_context

router = APIRouter()


@router.get("/api/legal/state")
async def state(request: Request):
    return await request.app.state.search.state()


@router.get("/api/legal/ai-status")
async def ai_status(request: Request):
    return await request.app.state.search.ai_status()


@router.post("/api/legal/conversations")
async def new_conversation(request: Request):
    create = request.app.state.search.repository.create_conversation
    timing = getattr(request.state, "conversation_create_timing", None)
    if timing is None:
        return await run_blocking(create)

    timing.mark("handler")

    def create_timed():
        timing.mark("storage_start")
        try:
            return create()
        finally:
            timing.mark("storage_done")

    conversation = await run_blocking(create_timed)
    timing.conversation_id = conversation["id"]
    return conversation


@router.get("/api/legal/conversations/{identifier}")
async def get_conversation(identifier: str, request: Request):
    resources = request.app.state.search
    return await run_blocking(resources.repository.conversation, identifier)


@router.patch("/api/legal/conversations/{identifier}")
async def rename_conversation(identifier: str, request: Request):
    value = await read_body(request)
    title = required_text(value.get("title"), "对话名称", 100)
    return await request.app.state.search.conversations.rename(identifier, title)


@router.delete("/api/legal/conversations/{identifier}")
async def delete_conversation(identifier: str, request: Request):
    await request.app.state.search.conversations.delete(identifier)
    return {"deleted": identifier}


@router.get("/api/legal/chat/requests/{identifier}")
async def conversation_for_request(identifier: str, request: Request):
    resources = request.app.state.search
    return await run_blocking(resources.repository.for_request, identifier)


@router.post("/api/legal/chat")
async def chat(request: Request):
    resources = request.app.state.search
    value = await read_body(request)
    message = required_text(value.get("message"), "消息", 6000)
    request_id = required_text(value.get("requestId"), "请求编号", 120)
    chat_id = required_text(value.get("conversationId"), "会话编号", 160)
    attachment_id = (
        required_text(value["attachmentId"], "附件编号", 160) if "attachmentId" in value else None
    )
    clarification_id = (
        required_text(value["clarificationRequestId"], "文件选择请求编号", 120)
        if "clarificationRequestId" in value
        else None
    )
    library_item_id = (
        required_text(value["libraryItemId"], "资料编号", 12) if "libraryItemId" in value else None
    )
    if library_item_id is not None:
        if re.fullmatch(r"[0-9a-f]{12}", library_item_id) is None:
            raise ServiceError(400, "资料编号格式无效。")
        if attachment_id is not None or clarification_id is not None:
            raise ServiceError(400, "指定 Data Bank 资料时，请先移除附件或资料选择。")
    if clarification_id and attachment_context.attachment_ordinal(message) is None:
        raise ServiceError(400, "文件选项需要提供有效的序号。")
    context = {
        "attachment_id": attachment_id,
        "clarification_request_id": clarification_id,
        "library_item_id": library_item_id,
    }
    catalog = getattr(request.app.state, "shared_library", None)
    async with resources.locks.hold(chat_id) as lease:
        cached = await run_blocking(
            resources.repository.cached_turn,
            chat_id,
            message,
            request_id,
            **context,
        )
        if library_item_id is not None:
            if catalog is None:
                raise ServiceError(503, "资料库全文问答尚未配置。")
            library = catalog.for_user(request.state.user, request.app.state.library)
            await run_blocking(library.require_published_item, library_item_id)
        if cached:
            worker = resources.chat_worker()
        else:
            if (
                not resources.provider.public().get("configured")
                and getattr(resources.provider, "bind_ai", None) is None
            ):
                raise ServiceError(503, "助手尚未配置模型。")
            if attachment_id:
                saved_chat = await run_blocking(resources.repository.conversation, chat_id)
                files = (
                    attachment_context.attachments_for(saved_chat)
                    if resources.document_reader is not None
                    else []
                )
                if all(file["id"] != attachment_id for file in files):
                    raise ServiceError(404, "当前会话中找不到该附件。")
            if catalog is None:
                worker = resources.chat_worker()
            else:
                settings = request.app.state.settings
                company = settings.data_bank_company_name
                if library_item_id is None:
                    library = catalog.for_user(request.state.user, request.app.state.library)
                worker = resources.chat_worker(
                    contract_lookup=catalog.search_contracts if company else None,
                    contract_company=company,
                    material_lookup=catalog.search_related,
                    material_reader=library.detail,
                    library_snapshot=catalog.retrieval_snapshot,
                    library_validate=catalog.validate_retrieval_snapshot,
                    company_aliases=settings.data_bank_company_aliases,
                )
        if "text/event-stream" in request.headers.get("accept", ""):
            return await chat_response(
                worker,
                chat_id,
                message,
                request_id,
                lease=lease,
                actor=getattr(request.state, "user", None),
                reauthenticate=getattr(request.state, "reauthenticate", None),
                **context,
            )
        return await worker.execute(chat_id, message, request_id, **context)
