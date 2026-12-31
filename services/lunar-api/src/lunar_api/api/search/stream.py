import asyncio
from contextlib import aclosing, suppress
from time import perf_counter

from fastapi.responses import StreamingResponse

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import event
from lunar_api.repositories.search.execution_log import search_event
from lunar_api.storage.database import DATABASE_ERRORS

_PUBLIC_ASSISTANT_FIELDS = (
    "id",
    "role",
    "content",
    "status",
    "createdAt",
    "requestId",
    "kind",
    "summary",
    "sources",
    "retrieval",
    "attachmentContext",
    "materialContext",
    "materialClarification",
    "attachmentClarification",
)
# Match the browser's SSE event size limit. Large answers can use the receipt lookup.
_MAX_COMPLETION_BYTES = 2_000_000


def _completion_receipt(result, chat_id, request_id):
    receipt = {"conversationId": chat_id, "requestId": request_id, "cached": result["cached"]}
    conversation = result.get("conversation")
    if not isinstance(conversation, dict) or conversation.get("id") != chat_id:
        return receipt
    messages = conversation.get("messages")
    if not isinstance(messages, list):
        return receipt
    assistant = next(
        (
            message
            for message in reversed(messages)
            if isinstance(message, dict)
            and message.get("requestId") == request_id
            and message.get("role") == "assistant"
            and message.get("status") == "complete"
            and isinstance(message.get("content"), str)
        ),
        None,
    )
    if assistant is None:
        return receipt
    final_receipt = {
        **receipt,
        "assistantMessage": {
            key: assistant[key] for key in _PUBLIC_ASSISTANT_FIELDS if key in assistant
        },
    }
    revision = conversation.get("revision")
    if (
        not result["cached"]
        and isinstance(revision, int)
        and 2 <= revision < 2**53
        and len(messages) >= 2
        and messages[-1] is assistant
        and assistant.get("id") == "assistant:" + request_id
        and isinstance(previous := messages[-2], dict)
        and previous.get("id") == "user:" + request_id
        and previous.get("role") == "user"
    ):
        # Reserving and completing the turn each advance the revision once.
        # Any other write makes this check fail for a pre-send client snapshot.
        final_receipt["previousConversationRevision"] = revision - 2
        final_receipt["conversationRevision"] = revision
    if len(event("done", final_receipt).encode("utf-8")) <= _MAX_COMPLETION_BYTES:
        return final_receipt
    return receipt


def _is_current_session(reauthenticate, actor):
    try:
        current = reauthenticate()
    except DATABASE_ERRORS:
        return False
    return current is not None and (current["id"], current["storagePrefix"]) == (
        actor["id"],
        actor["storagePrefix"],
    )


def _has_reply_text(kind, value):
    if kind == "delta":
        content = value.get("text")
    elif kind == "done":
        content = value.get("assistantMessage", {}).get("content")
    else:
        return False
    return isinstance(content, str) and bool(content.strip())


class ReservedStreamingResponse(StreamingResponse):
    def __init__(self, *args, release, **kwargs):
        self.release = release
        super().__init__(*args, **kwargs)

    async def __call__(self, scope, receive, send):
        try:
            # A failed ASGI send can leave the generator suspended at its last yield.
            async with aclosing(self.body_iterator):
                return await super().__call__(scope, receive, send)
        finally:
            self.release()


async def chat_response(
    worker,
    chat_id,
    message,
    request_id,
    *,
    lease,
    attachment_id=None,
    clarification_request_id=None,
    library_item_id=None,
    actor=None,
    reauthenticate=None,
):
    """Keep this conversation reserved through streaming and disconnected cancellation."""
    started = perf_counter()

    async def output():
        queue = asyncio.Queue(maxsize=32)

        async def emit(kind, value):
            await queue.put((kind, value))

        async def run():
            try:
                result = await worker.execute(
                    chat_id,
                    message,
                    request_id,
                    emit=emit,
                    attachment_id=attachment_id,
                    clarification_request_id=clarification_request_id,
                    library_item_id=library_item_id,
                )
                receipt = _completion_receipt(result, chat_id, request_id)
                if "assistantMessage" in receipt and (
                    reauthenticate is None
                    or actor is None
                    or not await run_blocking(_is_current_session, reauthenticate, actor)
                ):
                    for key in (
                        "assistantMessage",
                        "previousConversationRevision",
                        "conversationRevision",
                    ):
                        receipt.pop(key, None)
                await emit("done", receipt)
            except ServiceError as error:
                if asyncio.current_task().cancelling():
                    raise asyncio.CancelledError() from error
                await emit("error", {"error": error.message})
            except Exception as error:
                if asyncio.current_task().cancelling():
                    raise asyncio.CancelledError() from error
                await emit("error", {"error": "回复暂时失败，请刷新会话查看实际结果。"})
            finally:
                lease.release()

        task = asyncio.create_task(run())
        first_reply = None
        status = "cancelled"
        cached = None
        try:
            while True:
                kind, value = await queue.get()
                packet = event(kind, value)
                if first_reply is None and _has_reply_text(kind, value):
                    first_reply = perf_counter()
                yield packet
                if kind == "done":
                    status = "completed"
                    cached = value["cached"]
                    search_event(
                        "stream.done", request_id, chat_id, inlineAnswer="assistantMessage" in value
                    )
                    break
                if kind == "error":
                    status = "failed"
                    break
        finally:
            search_event(
                "stream.finished",
                request_id,
                chat_id,
                status=status,
                cached=cached,
                serverFirstReplyMs=round((first_reply - started) * 1000, 3)
                if first_reply is not None
                else None,
                serverTotalMs=round((perf_counter() - started) * 1000, 3),
            )
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            lease.release()

    response = ReservedStreamingResponse(
        output(),
        media_type="text/event-stream",
        release=lease.release,
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    lease.deferred = True
    return response
