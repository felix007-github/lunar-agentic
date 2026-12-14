"""Upload and read conversation HTML, including previously saved citations."""

import re
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response

from lunar_api.common.blocking import run_blocking
from lunar_api.common.citation_html import (
    CSP,
    MAX_BYTES,
    index_html,
    preview_html,
    render,
    sanitize,
    secure_html,
)
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.citations.repository import summary

router = APIRouter(prefix="/api/citations", tags=["citations"])


def detail(value):
    return summary(value) | {
        "candidates": value["candidates"],
        "previewHtml": preview_html(value["html"], value["candidates"]),
    }


def saved_document(request: Request, identifier: str):
    value = request.app.state.citations.get(identifier)
    if value.get("analysisStatus") == "completed" and value.get("resultMode") != "automatic":
        # Older saved results could contain pending candidates. Publish them as before.
        value["candidates"] = [
            candidate | {"status": "accepted"} if candidate["status"] == "pending" else candidate
            for candidate in value["candidates"]
        ]
    return value


@router.post("/documents", status_code=201)
async def upload(
    request: Request,
    file: Annotated[UploadFile, File()],
    conversationId: Annotated[str | None, Form()] = None,
    instruction: Annotated[str, Form(max_length=6000)] = "",
    include_preview: bool = True,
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
    return await run_blocking(detail if include_preview else summary, value)


@router.post("/documents/{identifier}/conversation")
async def conversation(identifier: str, request: Request):
    return await request.app.state.conversations.for_document(identifier)


@router.get("/documents/{identifier}")
def document(identifier: str, request: Request, include_preview: bool = True):
    value = saved_document(request, identifier)
    return detail(value) if include_preview else summary(value)


@router.get("/documents/{identifier}/export")
def export(identifier: str, request: Request):
    value = saved_document(request, identifier)
    content = secure_html(render(value["html"], value["candidates"]))
    filename = value["filename"]
    if any(candidate["status"] == "accepted" for candidate in value["candidates"]):
        filename = filename.rsplit(".", 1)[0] + "-citations.html"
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
