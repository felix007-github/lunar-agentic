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
    """A PDF/HTML pair under review."""

    review_case_id: str
    pdf_file_id: str
    html_file_id: str
    created_at: str
    update_at: str


class ReviewCaseListItem(ReviewCase):
    """Review case row enriched with display metadata."""

    pdf_filename: str
    html_filename: str


class ReviewCaseList(BaseModel):
    """Paginated review-case list."""

    items: list[ReviewCaseListItem] = Field(default_factory=list)
    total: int = 0
