"""Studio capabilities receive authorized snapshots, never business stores."""

import asyncio
from contextlib import suppress
from functools import partial

from lunar_ai.errors import AIServiceError
from lunar_ai.runtime.operation import rpc_operation
from lunar_ai.schemas.studio.contracts import validate
from lunar_ai.services.studio.gateway.provider import GatewayProvider


def _request_operation(schema):
    return rpc_operation(partial(_validate_request, schema))


def _validate_request(schema, payload, _context):
    if "request" not in payload:
        raise AIServiceError(422, "invalid-ai-request", "The request field is required.")
    return validate(schema, payload["request"])


@_request_operation("edit_request")
async def respond(request, context):
    return await GatewayProvider(context.model("studio")).respond(request)


@_request_operation("edit_request")
async def respond_stream(request, context):
    async def events():
        queue = asyncio.Queue(maxsize=32)

        async def emit(event, data):
            await queue.put({"type": "event", "event": event, "data": data})

        async def run():
            try:
                value = await GatewayProvider(context.model("studio")).respond(request, emit)
                await queue.put({"type": "result", "value": value})
            except Exception as error:
                await queue.put(error)

        task = asyncio.create_task(run())
        try:
            while True:
                item = await queue.get()
                if isinstance(item, Exception):
                    raise item
                yield item
                if item["type"] == "result":
                    break
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    return events()


@_request_operation("consolidation_request")
async def consolidation(request, context):
    return await GatewayProvider(context.model("studio")).chat_consolidation(request)


@_request_operation("validation_request")
async def validation(request, context):
    return await GatewayProvider(context.model("studio")).validate_consolidation(request)


def register(operations):
    operations.update(
        {
            "studio.respond": respond,
            "studio.respond_stream": respond_stream,
            "studio.consolidation": consolidation,
            "studio.validation": validation,
        }
    )
    from lunar_ai.runtime.studio.retrieval import register as register_retrieval

    register_retrieval(operations)
