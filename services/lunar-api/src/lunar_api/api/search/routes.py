"""Assistant HTTP contracts; resources and adapters come from application state."""

import re
from functools import partial

from fastapi import APIRouter, Request, Response

from lunar_api.api.search.stream import chat_response
from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import read_body, required_text
from lunar_api.services.search import attachment as attachment_context

router = APIRouter()


def _library_item_id(value):
    identifier = required_text(value, "资料编号", 12)
    if re.fullmatch(r"[0-9a-f]{12}", identifier) is None:
        raise ServiceError(400, "资料编号格式无效。")
    return identifier


async def _published_library(request, identifier):
    catalog = getattr(request.app.state, "shared_library", None)
    if catalog is None:
        raise ServiceError(503, "资料库全文问答尚未配置。")
    library = catalog.for_user(request.state.user, request.app.state.library)
    await run_blocking(library.require_published_item, identifier)
    return library


@router.get("/api/legal/state")
async def state(request: Request):
    return await request.app.state.search.state()


@router.get("/api/legal/ai-status")
async def ai_status(request: Request):
    return await request.app.state.search.ai_status()


@router.post("/api/legal/conversations")
async def new_conversation(request: Request):
    create = request.app.state.search.repository.create_conversation
    value = await read_body(request)
    options = {}
    if value.get("libraryItemId") is not None:
        library_item_id = _library_item_id(value["libraryItemId"])
        await _published_library(request, library_item_id)
        options["library_item_id"] = library_item_id
    timing = getattr(request.state, "conversation_create_timing", None)
    if timing is None:
        return await run_blocking(create, **options)

    timing.mark("handler")

    def create_timed():
        timing.mark("storage_start")
        try:
            return create(**options)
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


@router.patch("/api/legal/conversations/{identifier}/library-scope")
async def update_conversation_library_scope(identifier: str, request: Request):
    value = await read_body(request)
    if "libraryItemId" not in value:
        raise ServiceError(400, "请指定资料编号或传入 null 移除资料范围。")
    item_id = (
        _library_item_id(value["libraryItemId"]) if value["libraryItemId"] is not None else None
    )
    resources = request.app.state.search
    async with resources.locks.hold(identifier):
        if item_id is not None:
            await _published_library(request, item_id)
        return await run_blocking(resources.repository.set_library_scope, identifier, item_id)


@router.delete("/api/legal/conversations/{identifier}")
async def delete_conversation(identifier: str, request: Request):
    await request.app.state.search.conversations.delete(identifier)
    return {"deleted": identifier}


@router.get("/api/legal/chat/requests/{identifier}")
async def conversation_for_request(identifier: str, request: Request):
    resources = request.app.state.search
    return await run_blocking(resources.repository.for_request, identifier)


@router.post("/api/legal/chat/metrics", status_code=204)
async def chat_metrics(request: Request):
    value = await read_body(request)
    request_id = value.get("requestId")
    first_reply = value.get("firstVisibleReplyMs")
    total = value.get("totalMs")
    if (
        set(value) != {"requestId", "firstVisibleReplyMs", "totalMs"}
        or not isinstance(request_id, str)
        or not re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", request_id
        )
        or type(first_reply) is not int
        or type(total) is not int
        or not 0 <= first_reply <= total <= 600_000
    ):
        raise ServiceError(400, "回复耗时指标格式无效。")

    repository = request.app.state.search.repository
    await run_blocking(repository.record_browser_metrics, request_id, first_reply, total)
    return Response(status_code=204)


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
    library_item_id = _library_item_id(value["libraryItemId"]) if "libraryItemId" in value else None
    if library_item_id is not None and (attachment_id is not None or clarification_id is not None):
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
            library = await _published_library(request, library_item_id)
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
                    material_reader=partial(library.detail, for_answer=True),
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
