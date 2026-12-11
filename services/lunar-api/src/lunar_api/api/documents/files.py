"""File upload + download endpoints."""

from __future__ import annotations

from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from lunar_api.api.documents.dependencies import get_store
from lunar_api.common.citation_html import CSP
from lunar_api.repositories.documents.store import (
    ALLOWED_TYPES,
    FileNotFoundInStore,
    InvalidHtml,
    Store,
)
from lunar_api.schemas.documents.files import FileRecord, SkippedFile, UploadResult

router = APIRouter(prefix="/api/files", tags=["files"])


@router.post("", response_model=UploadResult)
async def upload_files(
    files: Annotated[list[UploadFile], File()],
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> UploadResult:
    """Batch-upload PDFs and/or HTML files.

    Each accepted file is content-addressed (sha256); re-uploading identical
    content returns the existing id with ``deduplicated=true``. Files with an
    unsupported extension are skipped (not fatal to the batch).
    """
    result = UploadResult()
    username = (getattr(request.state, "user", None) or {}).get("username")
    for upload in files:
        name = upload.filename or "unnamed"
        ext = PurePath(name).suffix.lower()
        file_type = ALLOWED_TYPES.get(ext)
        if file_type is None:
            result.skipped.append(
                SkippedFile(filename=name, reason=f"unsupported type: {ext or '(none)'}")
            )
            continue
        data = await upload.read()
        try:
            row, deduplicated = store.save_file(name, file_type, data, modifier_username=username)
        except InvalidHtml as exc:
            result.skipped.append(SkippedFile(filename=name, reason=str(exc)))
            continue
        result.files.append(
            FileRecord(
                file_id=row["id"],
                filename=row["filename"],
                file_type=row["file_type"],
                size=row["size"],
                deduplicated=deduplicated,
            )
        )
    return result


@router.get("/{file_id}/download")
def download_file(file_id: str, *, store: Annotated[Store, Depends(get_store)]) -> FileResponse:
    """Return the file's bytes. HTML is always a download, never a rendered page."""
    try:
        row = store.get_file(file_id)
    except FileNotFoundInStore:
        raise HTTPException(status_code=404, detail=f"Unknown file: {file_id}") from None
    html = row["file_type"] == "text/html"
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    }
    if html:
        # Defense in depth: the frontend fetches this URL and reads text, while a
        # direct navigation must not execute stored HTML on the API origin.
        headers["Content-Security-Policy"] = CSP
    return FileResponse(
        path=store.files_dir / file_id,
        media_type=row["file_type"],
        filename=row["filename"],
        content_disposition_type="attachment" if html else "inline",
        headers=headers,
    )
