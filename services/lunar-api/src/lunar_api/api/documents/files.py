"""File upload + download endpoints."""

from __future__ import annotations

from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ...documents.schemas import FileRecord, SkippedFile, UploadResult
from ...documents.storage import ALLOWED_TYPES, FileNotFoundInStore, InvalidHtml, Store
from .dependencies import get_store

router = APIRouter(prefix="/api/files", tags=["files"])


@router.post("", response_model=UploadResult)
async def upload_files(
    files: Annotated[list[UploadFile], File()],
    *,
    store: Annotated[Store, Depends(get_store)],
) -> UploadResult:
    """Batch-upload PDFs and/or HTML files.

    Each accepted file is content-addressed (sha256); re-uploading identical
    content returns the existing id with ``deduplicated=true``. Files with an
    unsupported extension are skipped (not fatal to the batch).
    """
    result = UploadResult()
    for upload in files:
        name = upload.filename or "unnamed"
        ext = PurePath(name).suffix.lower()
        content_type = ALLOWED_TYPES.get(ext)
        if content_type is None:
            result.skipped.append(
                SkippedFile(filename=name, reason=f"unsupported type: {ext or '(none)'}")
            )
            continue
        data = await upload.read()
        try:
            row, deduplicated = store.save_file(name, content_type, data)
        except InvalidHtml as exc:
            result.skipped.append(SkippedFile(filename=name, reason=str(exc)))
            continue
        result.files.append(
            FileRecord(
                file_id=row["id"],
                filename=row["filename"],
                content_type=row["content_type"],
                size=row["size"],
                deduplicated=deduplicated,
            )
        )
    return result


@router.get("/{file_id}/download")
def download_file(file_id: str, *, store: Annotated[Store, Depends(get_store)]) -> FileResponse:
    """Return the file's bytes inline (the frontend fetches and reads content)."""
    try:
        row = store.get_file(file_id)
    except FileNotFoundInStore:
        raise HTTPException(status_code=404, detail=f"Unknown file: {file_id}") from None
    return FileResponse(
        path=store.files_dir / file_id,
        media_type=row["content_type"],
        filename=row["filename"],
        content_disposition_type="inline",
    )
