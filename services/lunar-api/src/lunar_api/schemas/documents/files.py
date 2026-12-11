"""File upload/download API schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class FileRecord(BaseModel):
    """A stored file's metadata."""

    file_id: str = Field(description="sha256 hex of the file content.")
    filename: str = Field(description="Original filename of the first upload.")
    file_type: str = Field(description="MIME type of the stored file.")
    size: int = Field(description="Size in bytes.")
    deduplicated: bool = Field(
        default=False,
        description="True if this upload matched existing content and was not re-stored.",
    )


class SkippedFile(BaseModel):
    """An upload entry that was rejected."""

    filename: str
    reason: str


class UploadResult(BaseModel):
    """Response of a batch upload: accepted files + skipped entries."""

    files: list[FileRecord] = Field(default_factory=list)
    skipped: list[SkippedFile] = Field(default_factory=list)
