"""Authenticated Data Bank reads and permission-checked resource management."""

import re
from pathlib import PurePath
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from lunar_api.citations.html import CSP
from lunar_api.common.blocking import run_blocking
from lunar_api.documents.schemas import ReviewCaseHtmlUpdate
from lunar_api.documents.storage import ALLOWED_TYPES
from lunar_api.library import DocumentType, DocumentTypeFilter, IntakeSourceFilter

router = APIRouter(prefix="/api/library", tags=["library"])


class RenameItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, Field(strict=True)]


def library(request: Request):
    local = request.app.state.library
    shared = getattr(request.app.state, "shared_library", None)
    return shared.for_user(request.state.user, local) if shared is not None else local


@router.get("")
def items(
    request: Request,
    page: Annotated[int, Query(ge=1)] = 1,
    size: Annotated[int, Query(ge=1, le=100)] = 10,
    q: Annotated[str, Query(max_length=200)] = "",
    item_id: Annotated[str, Query(alias="id", max_length=200)] = "",
    source: Literal["all", "file", "reference"] = "all",
    title: Annotated[str, Query(max_length=200)] = "",
    uploader: Annotated[str, Query(max_length=200)] = "",
    uploader_name: Annotated[list[Annotated[str, Field(max_length=200)]] | None, Query()] = None,
    document_type: Annotated[list[DocumentTypeFilter] | None, Query()] = None,
    intake_source: Annotated[list[IntakeSourceFilter] | None, Query()] = None,
):
    return library(request).list(
        page=page,
        size=size,
        q=q,
        item_id=item_id,
        source=source,
        title=title,
        uploader=uploader,
        uploader_name=uploader_name,
        document_type=document_type,
        intake_source=intake_source,
    )


@router.post("/files", status_code=201)
async def upload(
    request: Request,
    files: Annotated[list[UploadFile], File()],
    document_type: Annotated[DocumentType, Form()],
):
    accepted, skipped = [], []
    for file in files:
        filename = re.split(r"[/\\]", file.filename or "unnamed")[-1]
        filename = re.sub(r"[\x00-\x1f\x7f]", "", filename)[:180] or "unnamed"
        content_type = ALLOWED_TYPES.get(PurePath(filename).suffix.lower())
        try:
            if content_type is None:
                skipped.append({"filename": filename, "reason": "仅支持 PDF、HTML 文件。"})
            else:
                accepted.append((filename, content_type, await file.read()))
        finally:
            await file.close()
    result = await run_blocking(
        library(request).upload,
        accepted,
        document_type,
        uploader=getattr(request.state, "user", None),
    )
    result["skipped"].extend(skipped)
    return result


@router.post("/import")
async def import_existing(request: Request):
    return await library(request).import_existing()


@router.get("/items/{identifier}")
def detail(identifier: str, request: Request):
    return library(request).detail(identifier)


@router.patch("/items/{identifier}")
def rename(identifier: str, body: RenameItem, request: Request):
    return {"item": library(request).rename(identifier, body.title)}


@router.post("/items/{identifier}/review")
def open_html_review(identifier: str, request: Request):
    return library(request).open_html_review(identifier)


@router.put("/items/{identifier}/html")
def update_review_html(identifier: str, body: ReviewCaseHtmlUpdate, request: Request):
    return {"item": library(request).update_review_html(identifier, body.html)}


@router.get("/items/{identifier}/download")
def download(identifier: str, request: Request, inline: bool = False):
    item, content = library(request).resolve(identifier, for_download=True)
    content_type = item["contentType"]
    disposition = "inline" if inline and content_type == "application/pdf" else "attachment"
    filename = quote(item["filename"], safe="")
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    if content_type == "text/html":
        headers["Content-Security-Policy"] = CSP
    return Response(content, media_type=content_type, headers=headers)


@router.delete("/items/{identifier}", status_code=204)
def delete(identifier: str, request: Request):
    library(request).delete(identifier)
    return Response(status_code=204)


@router.delete("/reviews/{identifier}", status_code=204)
def delete_review(identifier: str, request: Request):
    library(request).delete_review(identifier)
    return Response(status_code=204)
