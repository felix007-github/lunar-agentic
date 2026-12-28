"""Authenticated Data Bank reads and permission-checked resource management."""

import re
from pathlib import PurePath
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from lunar_api.api.documents.dependencies import (
    edit_lease_hold_stream,
    edit_lease_stream,
    require_document_actor,
)
from lunar_api.common.blocking import run_blocking
from lunar_api.common.citation_html import CSP
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.store import ALLOWED_TYPES
from lunar_api.schemas.documents.html import (
    HtmlDocumentEditLease,
    HtmlDocumentEditLeaseRequest,
    HtmlDocumentEditLeaseToken,
    HtmlDocumentUpdate,
)
from lunar_api.services.library import DocumentType, DocumentTypeFilter, IntakeSourceFilter

router = APIRouter(prefix="/api/library", tags=["library"])


class RenameItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, Field(strict=True)]


class IndexStatusRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_ids: list[Annotated[str, Field(pattern=r"^[0-9a-f]{12}$")]] = Field(
        alias="itemIds", min_length=1, max_length=100
    )


def library(request: Request, *, actor=None):
    local = request.app.state.library
    shared = getattr(request.app.state, "shared_library", None)
    return shared.for_user(actor or request.state.user, local) if shared is not None else local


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
        file_type = ALLOWED_TYPES.get(PurePath(filename).suffix.lower())
        try:
            if file_type is None:
                skipped.append({"filename": filename, "reason": "仅支持 PDF、HTML 文件。"})
            else:
                accepted.append((filename, file_type, await file.read()))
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


@router.post("/index-status")
def index_status(request: Request, body: IndexStatusRequest):
    if getattr(request.app.state, "shared_library", None) is None:
        return {"statuses": {}}
    return {"statuses": library(request).index_statuses(body.item_ids)}


@router.get("/items/{identifier}")
def detail(identifier: str, request: Request):
    return library(request).detail(identifier)


@router.post("/items/{identifier}/index-retry", status_code=202)
def retry_index(identifier: str, request: Request):
    if getattr(request.app.state, "shared_library", None) is None:
        raise ServiceError(503, "索引服务暂不可用。")
    library(request).retry_index(identifier)
    return {"status": "queued"}


@router.patch("/items/{identifier}")
def rename(identifier: str, body: RenameItem, request: Request):
    return {"item": library(request).rename(identifier, body.title)}


@router.put("/items/{identifier}/html")
def update_html(identifier: str, body: HtmlDocumentUpdate, request: Request):
    return library(request).update_html(
        identifier,
        body.html,
        expected_version=body.expected_version,
        lease_id=body.lease_id,
        actor_id=(getattr(request.state, "user", None) or {}).get("id"),
    )


@router.post("/items/{identifier}/edit-lease", response_model=HtmlDocumentEditLease)
def html_edit_lease(
    identifier: str,
    body: HtmlDocumentEditLeaseRequest,
    request: Request,
    actor: Annotated[dict, Depends(require_document_actor)],
    renew_only: bool = False,
):
    return library(request).edit_lease(
        identifier, actor=actor, lease_id=body.lease_id, acquire=body.acquire, renew_only=renew_only
    )


@router.get("/items/{identifier}/edit-lease/events", dependencies=[Depends(require_document_actor)])
def html_edit_lease_events(identifier: str, request: Request):
    return edit_lease_stream(request, library(request).html_edit_watch(identifier))


@router.post("/items/{identifier}/edit-lease/hold")
def hold_html_edit_lease(
    identifier: str,
    body: HtmlDocumentEditLeaseToken,
    request: Request,
    actor: Annotated[dict, Depends(require_document_actor)],
):
    def renew(current):
        return library(request, actor=current).edit_lease(
            identifier, actor=current, lease_id=body.lease_id, acquire=True, renew_only=True
        )

    return edit_lease_hold_stream(request, actor, renew)


@router.post("/items/{identifier}/edit-lease/release", status_code=204)
def release_html_edit_lease(
    identifier: str,
    body: HtmlDocumentEditLeaseToken,
    request: Request,
    actor: Annotated[dict, Depends(require_document_actor)],
) -> Response:
    library(request).release_edit_lease(identifier, actor=actor, lease_id=body.lease_id)
    return Response(status_code=204)


@router.get("/items/{identifier}/download")
def download(identifier: str, request: Request, inline: bool = False):
    item, content = library(request).resolve(identifier, for_download=True)
    file_type = item["fileType"]
    disposition = "inline" if inline and file_type == "application/pdf" else "attachment"
    filename = quote(item["filename"], safe="")
    headers = {
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{filename}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }
    if file_type == "text/html":
        headers["Content-Security-Policy"] = CSP
    return Response(content, media_type=file_type, headers=headers)


@router.delete("/items/{identifier}", status_code=204)
def delete(identifier: str, request: Request):
    library(request).delete(identifier)
    return Response(status_code=204)
