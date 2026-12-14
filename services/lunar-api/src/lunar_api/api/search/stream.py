import asyncio
from contextlib import suppress

from fastapi.responses import StreamingResponse

from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import event


class ReservedStreamingResponse(StreamingResponse):
    def __init__(self, *args, release, **kwargs):
        self.release = release
        super().__init__(*args, **kwargs)

    async def __call__(self, scope, receive, send):
        try:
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
):
    """Keep this conversation reserved through streaming and disconnected cancellation."""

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
                )
                await emit(
                    "done",
                    {
                        "conversationId": chat_id,
                        "requestId": request_id,
                        "cached": result["cached"],
                    },
                )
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
        try:
            while True:
                kind, value = await queue.get()
                yield event(kind, value)
                if kind in ("done", "error"):
                    break
        finally:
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
