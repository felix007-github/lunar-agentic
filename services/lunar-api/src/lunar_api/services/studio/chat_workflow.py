import asyncio
import logging

import anyio

from lunar_api.common.studio.errors import ServiceError
from lunar_api.schemas.studio.contracts import transport_response
from lunar_api.services.studio.chat import finishes_turn

logger = logging.getLogger(__name__)


async def run_chat(request, turn, chat, provider, emit=None, *, finalize=None):
    prepared = saved = False

    async def record(status, message=None):
        if turn and prepared and not saved:
            try:
                with anyio.CancelScope(shield=True):
                    await chat.report(
                        request["documentId"],
                        turn,
                        {"outcome": status, **({"message": message} if message else {})},
                    )
            except Exception:
                logger.error("Could not persist chat outcome")

    try:
        model_request = await chat.prepare(request, turn) if turn else request
        prepared = True
        if emit:
            await emit(
                "progress", {"stage": "generating", "message": "AI 服务已接收请求，正在生成结果"}
            )
        result = await provider.respond(model_request, emit)
        if emit:
            await emit("progress", {"stage": "validating", "message": "回复已生成，正在校验结果"})
        result = transport_response(request, result)
        if turn and finishes_turn(request, result):
            persistence = asyncio.create_task(
                finalize(model_request, result)
                if finalize is not None
                else chat.finish(model_request, turn, result)
            )
            try:
                await asyncio.shield(persistence)
            except asyncio.CancelledError:
                # Keep the entire validated result commit alive after a disconnect.
                with anyio.CancelScope(shield=True):
                    while not persistence.done():
                        try:
                            await asyncio.shield(persistence)
                        except asyncio.CancelledError:
                            continue
                        except Exception:
                            break
                    if persistence.cancelled() or persistence.exception() is not None:
                        await record("error", "聊天记录保存失败，请重新加载。")
                    else:
                        saved = True
                raise
            saved = True
        return result
    except asyncio.CancelledError:
        await record("stopped")
        raise
    except ServiceError as error:
        if error.status == 409:
            prepared = False
        await record("error", error.message)
        raise
    except Exception as error:
        await record("error", "本次请求未完成，请重新发送。")
        raise ServiceError(502, "provider-failed", "The AI provider request failed.") from error
