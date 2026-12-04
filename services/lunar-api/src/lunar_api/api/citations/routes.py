"""Upload HTML, generate citation results, and download annotated files."""

import re
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response

from lunar_api.citations.html import (
    CSP,
    MAX_BYTES,
    index_html,
    preview_html,
    render,
    sanitize,
    secure_html,
)
from lunar_api.citations.repository import summary
from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import read_body

router = APIRouter(prefix="/api/citations", tags=["citations"])


def detail(value):
    return summary(value) | {
        "candidates": value["candidates"],
        "previewHtml": preview_html(value["html"], value["candidates"]),
    }


@router.get("/documents")
def documents(request: Request):
    service = request.app.state.citations
    return {
        "items": service.repository.list(),
        "configured": bool(service.provider.public().get("configured")),
    }


@router.post("/documents", status_code=201)
async def upload(
    request: Request,
    file: Annotated[UploadFile, File()],
    conversationId: Annotated[str | None, Form()] = None,
    instruction: Annotated[str, Form(max_length=6000)] = "",
):
    if conversationId:
        await request.app.state.conversations.get(conversationId)
    filename = re.split(r"[/\\]", file.filename or "document.html")[-1]
    filename = re.sub(r"[\x00-\x1f\x7f]", "", filename)[:180]
    if not filename.lower().endswith((".html", ".htm")):
        raise ServiceError(400, "请选择 .html 或 .htm 文件。")
    try:
        data = await file.read(MAX_BYTES + 1)
    finally:
        await file.close()
    source = await run_blocking(sanitize, data)
    index = await run_blocking(index_html, source)
    value = await request.app.state.conversations.upload(
        filename,
        source,
        sum(len(block.text) for block in index.blocks),
        index.existing,
        conversationId,
        instruction.strip(),
    )
    return await run_blocking(detail, value)


@router.post("/documents/{identifier}/conversation")
async def conversation(identifier: str, request: Request):
    return await request.app.state.conversations.for_document(identifier)


@router.get("/documents/{identifier}")
def document(identifier: str, request: Request):
    return detail(request.app.state.citations.repository.get(identifier))


@router.post("/documents/{identifier}/analyze")
async def analyze(identifier: str, request: Request):
    body = await read_body(request)
    if set(body) != {"revision"}:
        raise ServiceError(400, "请提交当前文档版本。")
    try:
        value = await request.app.state.citations.analyze(identifier, body["revision"])
    finally:
        await request.app.state.conversations.sync_document(identifier)
    return await run_blocking(detail, value)


@router.get("/documents/{identifier}/export")
def export(identifier: str, request: Request):
    value = request.app.state.citations.repository.get(identifier)
    content = secure_html(render(value["html"], value["candidates"]))
    filename = value["filename"].rsplit(".", 1)[0] + "-citations.html"
    return Response(
        content,
        media_type="text/html",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            "Content-Security-Policy": CSP,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
