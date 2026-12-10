"""Review-case API schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ReviewCaseCreate(BaseModel):
    """Request body to pair a PDF file with an HTML file."""

    pdf_file_id: str
    html_file_id: str


class ReviewCaseHtmlUpdate(BaseModel):
    """Request body to replace a review case's HTML content."""

    html: str


class ReviewCase(BaseModel):
    """An HTML document under review, with an optional source PDF."""

    review_case_id: str
    pdf_file_id: str | None
    html_file_id: str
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
