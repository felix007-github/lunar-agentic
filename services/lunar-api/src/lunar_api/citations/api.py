"""Upload HTML, generate citation results, and download annotated files."""

import re
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response

from lunar_api.search.core.protocol import ServiceError, read_body

from .html import CSP, MAX_BYTES, index_html, preview_html, render, sanitize, secure_html
from .repository import now, summary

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
        request.app.state.search.repository.conversation(conversationId)
    filename = re.split(r"[/\\]", file.filename or "document.html")[-1]
    filename = re.sub(r"[\x00-\x1f\x7f]", "", filename)[:180]
    if not filename.lower().endswith((".html", ".htm")):
        raise ServiceError(400, "请选择 .html 或 .htm 文件。")
    try:
        data = await file.read(MAX_BYTES + 1)
    finally:
        await file.close()
    source = sanitize(data)
    index = index_html(source)
    value = request.app.state.citations.repository.create(
        filename,
        source,
        sum(len(block.text) for block in index.blocks),
        index.existing,
        conversationId,
        instruction.strip(),
    )
    if conversationId:
        try:
            request.app.state.search.repository.attach_citation(
                conversationId,
                value["id"],
                filename,
                instruction.strip(),
            )
        except Exception:
            with request.app.state.citations.repository.transaction() as db:
                db.execute("DELETE FROM citation_documents WHERE id=?", (value["id"],))
            raise
    return detail(value)


def sync_chat(request, value):
    if value.get("conversationId"):
        text = value["analysisMessage"]
        request.app.state.search.repository.sync_citation(
            value["conversationId"], value["id"], text, value["revision"]
        )


@router.post("/documents/{identifier}/conversation")
def conversation(identifier: str, request: Request):
    repository = request.app.state.citations.repository
    with repository.transaction() as db:
        value = repository.load(db, identifier)
        chat = request.app.state.search.repository.attach_citation(
            value.get("conversationId"),
            identifier,
            value["filename"],
            value.get("instruction", ""),
        )
        if value.get("conversationId") != chat["id"]:
            value.update(conversationId=chat["id"], revision=value["revision"] + 1, updatedAt=now())
            repository.save(db, value)
    sync_chat(request, value)
    return request.app.state.search.repository.conversation(chat["id"])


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
        sync_chat(request, request.app.state.citations.repository.get(identifier))
    return detail(value)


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
