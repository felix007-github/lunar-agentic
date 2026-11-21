import asyncio
from contextlib import suppress

from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from lunar_api.search.core.protocol import ServiceError, event


async def chat_response(worker, lock, chat_id, message, request_id, skill, *, resume=False):
    """Reserve the single-worker lock until completion or disconnected cancellation."""
    await lock.acquire()
    reserved = True

    def release():
        nonlocal reserved
        if reserved:
            reserved = False
            lock.release()

    async def output():
        queue = asyncio.Queue(maxsize=32)

        async def emit(kind, value):
            await queue.put((kind, value))

        async def run():
            try:
                result = await worker.resume(request_id, emit=emit) if resume else await worker.execute(chat_id, message, request_id, skill, emit=emit)
                await emit('done', result)
            except ServiceError as error:
                await emit('error', {'error': error.message})
            except Exception:
                await emit('error', {'error': '回复暂时失败，请刷新会话查看实际结果。'})
            finally:
                release()

        task = asyncio.create_task(run())
        try:
            while True:
                kind, value = await queue.get()
                yield event(kind, value)
                if kind in ('done', 'error'):
                    break
        finally:
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            release()

    return StreamingResponse(output(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'},
                             background=BackgroundTask(release))
