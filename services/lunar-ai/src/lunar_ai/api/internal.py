"""Internal compute routes, validation and request cancellation."""

import asyncio
import inspect
import json
import secrets
from contextlib import aclosing
from functools import partial

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from lunar_ai import __version__
from lunar_ai.errors import AIServiceError
from lunar_ai.identity import IDENTITY_HEADER, ROLE_HEADER, operation_role
from lunar_ai.protocol import MAX_REQUEST_BYTES


def safe_error(error):
    if isinstance(error, AIServiceError):
        return error
    if type(error).__module__.startswith("lunar_ai.") and (
        type(getattr(error, "status", None)) is int
        and isinstance(getattr(error, "message", None), str)
    ):
        return AIServiceError(
            error.status, getattr(error, "code", "ai-request-failed"), error.message
        )
    return AIServiceError(500, "ai-execution-failed", "AI execution failed.")


async def run_connected(request, action):
    """Cancel compute when the authenticated HTTP caller stops awaiting its result."""

    async def disconnected():
        # execute() already consumed the body. This task is its sole remaining receiver.
        while True:
            message = await request.receive()
            if message["type"] == "http.disconnect":
                return

    work = asyncio.create_task(action())
    connection = asyncio.create_task(disconnected())
    try:
        done, _ = await asyncio.wait((work, connection), return_when=asyncio.FIRST_COMPLETED)
        # A result that completed concurrently with socket closure remains a completed result.
        if work in done:
            return await work
        raise AIServiceError(499, "ai-request-cancelled", "The AI request was cancelled.")
    finally:
        for task in (work, connection):
            if not task.done():
                task.cancel()
        await asyncio.gather(work, connection, return_exceptions=True)


def register_routes(app: FastAPI, context, operations):
    settings = context.settings

    @app.get("/health")
    async def health():
        return {"status": "ok", "service": "lunar-ai", "version": __version__}

    @app.post("/internal/execute")
    async def execute(request: Request):
        authorization = request.headers.get("x-lunar-ai-token", "")
        if request.headers.get("origin") or not secrets.compare_digest(
            authorization.encode("utf-8"), settings.token.encode("utf-8")
        ):
            return JSONResponse(
                {
                    "error": AIServiceError(
                        401, "ai-unauthorized", "AI service authentication required."
                    ).as_dict()
                },
                status_code=401,
            )
        try:
            chunks, size = [], 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_REQUEST_BYTES:
                    raise AIServiceError(413, "ai-request-too-large", "AI request is too large.")
                chunks.append(chunk)
            try:
                value = json.loads(b"".join(chunks))
            except (ValueError, UnicodeError):
                raise AIServiceError(422, "invalid-ai-request", "Invalid AI request.") from None
            if (
                not isinstance(value, dict)
                or not {"operation", "payload"} <= set(value) <= {"operation", "payload", "stream"}
                or not isinstance(value["operation"], str)
                or not isinstance(value["payload"], dict)
                or type(value.get("stream", False)) is not bool
            ):
                raise AIServiceError(422, "invalid-ai-request", "Invalid AI request.")
            handler = operations.get(value["operation"])
            if handler is None:
                raise AIServiceError(404, "ai-operation-not-found", "Unknown AI capability.")
            expected_identity = request.headers.get(IDENTITY_HEADER)
            expected_role = request.headers.get(ROLE_HEADER)
            if expected_identity is not None or expected_role is not None:
                actual = context.identities.get(expected_role)
                if (
                    actual is None
                    or operation_role(value["operation"], value["payload"])
                    not in (None, expected_role)
                    or expected_identity is None
                    or not secrets.compare_digest(
                        expected_identity.encode("utf-8"), actual["fingerprint"].encode("ascii")
                    )
                ):
                    raise AIServiceError(
                        409,
                        "ai-identity-changed",
                        "AI implementation or model configuration changed.",
                    )
            if value.get("stream"):
                # Validate before sending headers, then run the prepared call under the limit.
                prepare_stream = getattr(handler, "prepare_stream", None)
                run = (
                    prepare_stream(value["payload"], context)
                    if prepare_stream is not None
                    else partial(handler, value["payload"], context)
                )

                async def events():
                    try:
                        async with context.capacity:
                            result = run()
                            if inspect.isawaitable(result):
                                result = await result
                            if hasattr(result, "__aiter__"):
                                async with aclosing(result) as stream:
                                    async for item in stream:
                                        yield json.dumps(item, ensure_ascii=False) + "\n"
                            else:
                                yield (
                                    json.dumps(
                                        {"type": "result", "value": result}, ensure_ascii=False
                                    )
                                    + "\n"
                                )
                            yield '{"type":"done"}\n'
                    except Exception as error:
                        yield json.dumps({"error": safe_error(error).as_dict()}) + "\n"

                return StreamingResponse(
                    events(),
                    media_type="application/x-ndjson",
                    headers={"Cache-Control": "no-store"},
                )

            async def invoke():
                async with context.capacity:
                    result = handler(value["payload"], context)
                    if inspect.isawaitable(result):
                        result = await result
                    if hasattr(result, "__aiter__"):
                        raise AIServiceError(
                            422, "ai-stream-required", "Streaming mode is required."
                        )
                    return {"result": result}

            return await run_connected(request, invoke)
        except Exception as error:
            safe = safe_error(error)
            return JSONResponse({"error": safe.as_dict()}, status_code=safe.status)
