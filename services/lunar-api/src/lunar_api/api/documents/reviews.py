"""Review cases for HTML documents and their optional source PDFs."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from lunar_api.api.documents.dependencies import (
    edit_lease_hold_stream,
    edit_lease_stream,
    get_store,
    require_document_actor,
    require_document_edit_permission,
)
from lunar_api.repositories.documents.store import (
    DocumentEditLeaseConflict,
    DocumentSaveConflict,
    FileNotFoundInStore,
    InvalidHtml,
    ReviewCaseNotFound,
    Store,
)
from lunar_api.schemas.documents.reviews import (
    ReviewCase,
    ReviewCaseCreate,
    ReviewCaseDocument,
    ReviewCaseEditLease,
    ReviewCaseEditLeaseRequest,
    ReviewCaseEditLeaseToken,
    ReviewCaseHtmlUpdate,
    ReviewCaseList,
    ReviewCaseListItem,
)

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
    body: ReviewCaseCreate, request: Request, *, store: Annotated[Store, Depends(get_store)]
) -> ReviewCase:
    """Pair an existing PDF file with an existing HTML file."""
    try:
        row = store.create_review_case(
            body.pdf_file_id,
            body.html_file_id,
            modifier_username=(getattr(request.state, "user", None) or {}).get("username"),
        )
    except FileNotFoundInStore as exc:
        raise HTTPException(status_code=404, detail=f"Unknown file: {exc.args[0]}") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return _to_review_case(row)


@router.get("/{review_case_id}", response_model=ReviewCaseDocument)
def get_review_case(
    review_case_id: str, *, store: Annotated[Store, Depends(get_store)]
) -> ReviewCaseDocument:
    """Return a review case with its source file names."""
    try:
        row = store.get_review_case_document(review_case_id)
    except ReviewCaseNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown review case: {review_case_id}"
        ) from None
    return ReviewCaseDocument(**_to_review_case_list_item(row).model_dump(), html=row["html"])


@router.put("/{review_case_id}/html", response_model=ReviewCaseDocument)
def update_review_case_html(
    review_case_id: str,
    body: ReviewCaseHtmlUpdate,
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> ReviewCaseDocument:
    """Replace a review case's HTML file content."""
    actor = getattr(request.state, "user", None)
    if actor is not None or getattr(request.app.state, "shared_library", None) is not None:
        actor = require_document_actor(request)
        require_document_edit_permission(actor)
    try:
        row = store.update_review_case_html(
            review_case_id,
            body.html,
            expected_version=body.expected_version,
            lease_id=body.lease_id,
            actor_id=actor["id"] if actor is not None else None,
            modifier_username=actor.get("username") if actor is not None else None,
        )
    except (DocumentSaveConflict, DocumentEditLeaseConflict) as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    except ReviewCaseNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown review case: {review_case_id}"
        ) from None
    except InvalidHtml as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return ReviewCaseDocument(**_to_review_case_list_item(row).model_dump(), html=row["html"])


@router.post("/{review_case_id}/edit-lease", response_model=ReviewCaseEditLease)
def review_case_edit_lease(
    review_case_id: str,
    body: ReviewCaseEditLeaseRequest,
    *,
    store: Annotated[Store, Depends(get_store)],
    actor: Annotated[dict, Depends(require_document_actor)],
    renew_only: bool = False,
):
    if body.acquire:
        require_document_edit_permission(actor)
    try:
        return store.edit_lease(
            review_case_id,
            actor_id=actor["id"],
            display_name=actor["displayName"],
            lease_id=body.lease_id,
            acquire=body.acquire,
            renew_only=renew_only,
        )
    except ReviewCaseNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown review case: {review_case_id}"
        ) from None


@router.get("/{review_case_id}/edit-lease/events", dependencies=[Depends(require_document_actor)])
def review_case_edit_lease_events(
    review_case_id: str,
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
):
    try:
        watch = store.review_edit_watch(review_case_id)
    except ReviewCaseNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown review case: {review_case_id}"
        ) from None
    return edit_lease_stream(request, watch)


@router.post("/{review_case_id}/edit-lease/hold")
def hold_review_case_edit_lease(
    review_case_id: str,
    body: ReviewCaseEditLeaseToken,
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
    actor: Annotated[dict, Depends(require_document_actor)],
):
    def renew(current):
        require_document_edit_permission(current)
        return store.edit_lease(
            review_case_id,
            actor_id=current["id"],
            display_name=current["displayName"],
            lease_id=body.lease_id,
            acquire=True,
            renew_only=True,
        )

    return edit_lease_hold_stream(request, actor, renew)


@router.post("/{review_case_id}/edit-lease/release", status_code=204)
def release_review_case_edit_lease(
    review_case_id: str,
    body: ReviewCaseEditLeaseToken,
    *,
    store: Annotated[Store, Depends(get_store)],
    actor: Annotated[dict, Depends(require_document_actor)],
) -> Response:
    store.release_edit_lease(review_case_id, actor_id=actor["id"], lease_id=body.lease_id)
    return Response(status_code=204)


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
        html_version=row["html_version"],
        created_at=row["created_at"],
        update_at=row["update_at"],
    )


def _to_review_case_list_item(row: dict) -> ReviewCaseListItem:
    return ReviewCaseListItem(
        review_case_id=row["id"],
        pdf_file_id=row["pdf_file_id"],
        html_file_id=row["html_file_id"],
        html_version=row["html_version"],
        created_at=row["created_at"],
        update_at=row["update_at"],
        pdf_filename=row["pdf_filename"],
        html_filename=row["html_filename"],
        display_name=row.get("display_name") if row["pdf_file_id"] is None else None,
    )
