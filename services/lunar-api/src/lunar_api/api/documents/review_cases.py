"""Review cases for HTML documents and their optional source PDFs."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response

from ...documents.schemas import (
    ReviewCase,
    ReviewCaseCreate,
    ReviewCaseHtmlUpdate,
    ReviewCaseList,
    ReviewCaseListItem,
)
from ...documents.storage import (
    FileNotFoundInStore,
    InvalidHtml,
    ReviewCaseNotFound,
    Store,
)
from .dependencies import get_store

router = APIRouter(prefix="/api/review-cases", tags=["review-cases"])


@router.get("", response_model=ReviewCaseList)
def list_review_cases(
    page: int = 1,
    size: int = 10,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> ReviewCaseList:
    """Return review cases newest-first."""
    rows, total = store.list_review_cases(page=page, size=size)
    return ReviewCaseList(items=[_to_review_case_list_item(row) for row in rows], total=total)


@router.post("", response_model=ReviewCase, status_code=201)
def create_review_case(
    body: ReviewCaseCreate, *, store: Annotated[Store, Depends(get_store)]
) -> ReviewCase:
    """Pair an existing PDF file with an existing HTML file."""
    try:
        row = store.create_review_case(body.pdf_file_id, body.html_file_id)
    except FileNotFoundInStore as exc:
        raise HTTPException(status_code=404, detail=f"Unknown file: {exc.args[0]}") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _to_review_case(row)


@router.get("/{review_case_id}", response_model=ReviewCaseListItem)
def get_review_case(
    review_case_id: str, *, store: Annotated[Store, Depends(get_store)]
) -> ReviewCaseListItem:
    """Return a review case with its source file names."""
    try:
        row = store.get_review_case(review_case_id)
    except ReviewCaseNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown review case: {review_case_id}"
        ) from None
    return _to_review_case_list_item(row)


@router.put("/{review_case_id}/html", response_model=ReviewCaseListItem)
def update_review_case_html(
    review_case_id: str,
    body: ReviewCaseHtmlUpdate,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> ReviewCaseListItem:
    """Replace a review case's HTML file content."""
    try:
        row = store.update_review_case_html(review_case_id, body.html)
    except ReviewCaseNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown review case: {review_case_id}"
        ) from None
    except InvalidHtml as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _to_review_case_list_item(row)


@router.delete("/{review_case_id}", status_code=204)
def delete_review_case(
    review_case_id: str,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> Response:
    """Delete a review case and any unreferenced source files."""
    try:
        store.delete_review_case(review_case_id)
    except ReviewCaseNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown review case: {review_case_id}"
        ) from None
    return Response(status_code=204)


def _to_review_case(row: dict) -> ReviewCase:
    return ReviewCase(
        review_case_id=row["id"],
        pdf_file_id=row["pdf_file_id"],
        html_file_id=row["html_file_id"],
        created_at=row["created_at"],
        update_at=row["update_at"],
    )


def _to_review_case_list_item(row: dict) -> ReviewCaseListItem:
    return ReviewCaseListItem(
        review_case_id=row["id"],
        pdf_file_id=row["pdf_file_id"],
        html_file_id=row["html_file_id"],
        created_at=row["created_at"],
        update_at=row["update_at"],
        pdf_filename=row["pdf_filename"],
        html_filename=row["html_filename"],
        display_name=row.get("display_name") if row["pdf_file_id"] is None else None,
    )
