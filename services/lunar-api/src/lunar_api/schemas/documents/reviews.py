"""Review-case API schemas."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

LeaseId = Annotated[
    str, Field(strict=True, min_length=32, max_length=32, pattern=r"^[0-9a-f]{32}$")
]


class ReviewCaseCreate(BaseModel):
    """Request body to pair a PDF file with an HTML file."""

    pdf_file_id: str
    html_file_id: str


class ReviewCaseHtmlUpdate(BaseModel):
    """Request body to replace a review case's HTML content."""

    html: str
    expected_version: str = Field(pattern=r"^[0-9a-f]{32}$")
    lease_id: LeaseId | None = None


class ReviewCaseEditLeaseToken(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lease_id: LeaseId


class ReviewCaseEditLeaseRequest(ReviewCaseEditLeaseToken):
    acquire: bool = Field(default=True, strict=True)


class ReviewCaseLeaseEditor(BaseModel):
    displayName: str


class ReviewCaseEditLease(BaseModel):
    acquired: bool
    editor: ReviewCaseLeaseEditor | None
    version: str | None


class ReviewCase(BaseModel):
    """An HTML document under review, with an optional source PDF."""

    review_case_id: str
    pdf_file_id: str | None
    html_file_id: str
    html_version: str
    created_at: str
    update_at: str


class ReviewCaseListItem(ReviewCase):
    """Review case row enriched with display metadata."""

    pdf_filename: str | None
    html_filename: str
    display_name: str | None = None


class ReviewCaseList(BaseModel):
    """Paginated review-case list."""

    items: list[ReviewCaseListItem] = Field(default_factory=list)
    total: int = 0


class ReviewCaseDocument(ReviewCaseListItem):
    """A canonical HTML snapshot paired with its durable save version."""

    html: str
