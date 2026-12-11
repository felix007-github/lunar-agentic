import asyncio
from collections.abc import Awaitable, Callable

import anyio
from fastapi.responses import StreamingResponse

from lunar_api.common.studio.errors import ServiceError
from lunar_api.common.studio.text import json_text


def event_frame(event, payload):
    return f"event: {event}\ndata: {json_text(payload)}\n\n"


def sse_response(work: Callable, request_id: str):
    async def generate():
        queue = asyncio.Queue(maxsize=32)

        async def emit(event, data):
            await queue.put((event, {"requestId": request_id, **data}))

        async def run():
            try:
                result = await work(emit)
                await emit("result", result)
            except ServiceError as error:
                await emit("error", {"error": {"code": error.code, "message": error.message}})
            except asyncio.CancelledError:
                raise
            except Exception:
                await emit(
                    "error",
                    {
                        "error": {
                            "code": "provider-failed",
                            "message": "The AI provider request failed.",
                        }
                    },
                )
            await queue.put(None)

        task = asyncio.create_task(run())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), 15)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if item is None:
                    break
                yield event_frame(*item)
        finally:
            with anyio.CancelScope(shield=True):
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Vary": "Accept",
        },
    )


async def run_connected(request, action: Awaitable):
    async def disconnected():
        while True:
            event = await request.receive()
            if event["type"] == "http.disconnect":
                return

    worker, monitor = asyncio.create_task(action), asyncio.create_task(disconnected())
    try:
        done, _ = await asyncio.wait((worker, monitor), return_when=asyncio.FIRST_COMPLETED)
        if worker in done:
            return await worker
        worker.cancel()
        with anyio.CancelScope(shield=True):
            await asyncio.gather(worker, return_exceptions=True)
        raise ServiceError(499, "request-cancelled", "Client disconnected.")
    finally:
        monitor.cancel()
        if not worker.done():
            worker.cancel()
        with anyio.CancelScope(shield=True):
            await asyncio.gather(worker, monitor, return_exceptions=True)
