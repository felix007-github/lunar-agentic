"""Legal-search HTTP contracts; resources and adapters come from application state."""

from fastapi import APIRouter, Request

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import read_body, required_text
from lunar_api.search.services import attachment_context
from lunar_api.search.services.tools import BASE_SKILL

from .chat_stream import chat_response

router = APIRouter()


@router.get("/api/legal/state")
async def state(request: Request):
    return await request.app.state.search.state()


@router.post("/api/legal/search")
async def search(request: Request):
    value = await read_body(request)
    return await request.app.state.search.execute(value.get("taskId"))


@router.get("/api/legal/searches/{identifier}")
async def search_snapshot(identifier: str, request: Request):
    return await request.app.state.search.snapshot(identifier)


@router.post("/api/legal/conversations")
async def new_conversation(request: Request):
    return await run_blocking(request.app.state.search.repository.create_conversation)


@router.get("/api/legal/conversations/{identifier}")
async def get_conversation(identifier: str, request: Request):
    resources = request.app.state.search
    chat = await run_blocking(resources.repository.conversation, identifier)
    return await (await resources.history_worker(chat=chat)).recovery.conversation(chat)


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
    chat = await run_blocking(resources.repository.for_request, identifier)
    return await (await resources.history_worker(chat=chat)).recovery.conversation(chat)


@router.get("/api/legal/chat/requests/{identifier}/run")
async def get_run(identifier: str, request: Request):
    resources = request.app.state.search
    run = await run_blocking(resources.repository.run, identifier)
    return await (await resources.history_worker(run=run)).recovery.status(identifier)


@router.post("/api/legal/chat/requests/{identifier}/resume")
async def resume_run(identifier: str, request: Request):
    resources = request.app.state.search
    value = await read_body(request)
    if value:
        raise ServiceError(400, "继续执行只接受空对象，原问题和执行条件由服务端快照恢复。")
    run = await run_blocking(resources.repository.run, identifier)
    async with resources.locks.hold(run["conversationId"]) as lease:
        run = await run_blocking(resources.repository.run, identifier)
        worker = (
            resources.chat_worker(await resources.binding())
            if run["status"] == "interrupted"
            else resources.chat_worker()
        )
        if run["status"] != "complete":
            status = await worker.recovery.status(identifier)
            if not status["resumable"]:
                raise ServiceError(409, status.get("reason") or "此请求不能继续执行。")
            if not resources.provider.public().get("configured"):
                raise ServiceError(503, "法律搜索服务尚未配置模型。")
        if "text/event-stream" in request.headers.get("accept", ""):
            return await chat_response(
                worker,
                None,
                None,
                None,
                identifier,
                None,
                resume=True,
                lease=lease,
            )
        return await worker.resume(identifier)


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
    if clarification_id and attachment_context.attachment_ordinal(message) is None:
        raise ServiceError(400, "文件选项需要提供有效的序号。")
    context = {"attachment_id": attachment_id, "clarification_request_id": clarification_id}
    async with resources.locks.hold(chat_id) as lease:
        cached = await run_blocking(
            resources.repository.cached_turn,
            chat_id,
            message,
            request_id,
            **context,
        )
        if cached:
            worker = resources.chat_worker()
            if "text/event-stream" in request.headers.get("accept", ""):
                return await chat_response(
                    worker,
                    None,
                    chat_id,
                    message,
                    request_id,
                    BASE_SKILL,
                    lease=lease,
                    **context,
                )
            return await worker.execute(chat_id, message, request_id, BASE_SKILL, **context)
        if not resources.provider.public().get("configured"):
            raise ServiceError(503, "法律搜索服务尚未配置模型。")
        saved_chat = await run_blocking(resources.repository.conversation, chat_id)
        files = (
            attachment_context.attachments_for(saved_chat)
            if resources.document_reader is not None
            else []
        )
        if attachment_id and all(file["id"] != attachment_id for file in files):
            raise ServiceError(404, "当前会话中找不到该附件。")
        bound, error = (
            await resources.optional_binding() if files else (await resources.binding(), None)
        )
        worker = resources.chat_worker(bound, error)
        skill = await resources.active(bound)
        if "text/event-stream" in request.headers.get("accept", ""):
            return await chat_response(
                worker,
                None,
                chat_id,
                message,
                request_id,
                skill,
                lease=lease,
                **context,
            )
        return await worker.execute(chat_id, message, request_id, skill, **context)
