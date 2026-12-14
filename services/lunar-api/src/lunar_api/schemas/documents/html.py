"""HTML document API schemas."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

LeaseId = Annotated[
    str, Field(strict=True, min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
]


class HtmlDocumentCreate(BaseModel):
    """Create a document from an existing HTML file."""

    model_config = ConfigDict(extra="forbid")
    html_file_id: str


class HtmlDocumentUpdate(BaseModel):
    """Save the HTML content of a document."""

    html: str
    expected_version: str = Field(pattern=r"^[0-9a-f]{32}$")
    lease_id: LeaseId | None = None


class HtmlDocumentEditLeaseToken(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease_id: LeaseId


class HtmlDocumentEditLeaseRequest(HtmlDocumentEditLeaseToken):
    acquire: bool = Field(default=True, strict=True)


class HtmlDocumentLeaseEditor(BaseModel):
    displayName: str


class HtmlDocumentEditLease(BaseModel):
    acquired: bool
    editor: HtmlDocumentLeaseEditor | None
    version: str | None


class HtmlDocument(BaseModel):
    """A stable HTML document and its current file and save version."""

    # The original wire field carries the same document UUID for existing clients.
    review_case_id: str
    html_file_id: str
    html_version: str
    created_at: str
    update_at: str


class HtmlDocumentListItem(HtmlDocument):
    """An HTML document with its displayed file name and title."""

    html_filename: str
    display_name: str | None = None


class HtmlDocumentList(BaseModel):
    """Paginated HTML document list."""

    items: list[HtmlDocumentListItem] = Field(default_factory=list)
    total: int = 0


class HtmlDocumentSnapshot(HtmlDocumentListItem):
    """A canonical HTML snapshot paired with its durable save version."""

    html: str
