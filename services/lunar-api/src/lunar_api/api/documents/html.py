"""Private HTML document routes."""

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
    HtmlDocumentNotFound,
    InvalidHtml,
    Store,
)
from lunar_api.schemas.documents.html import (
    HtmlDocument,
    HtmlDocumentCreate,
    HtmlDocumentEditLease,
    HtmlDocumentEditLeaseRequest,
    HtmlDocumentEditLeaseToken,
    HtmlDocumentList,
    HtmlDocumentListItem,
    HtmlDocumentSnapshot,
    HtmlDocumentUpdate,
)

router = APIRouter(tags=["html-documents"])


def _record_library_change(request: Request, document_id: str) -> None:
    catalog = getattr(request.app.state, "shared_library", None)
    actor = getattr(request.state, "user", None)
    if catalog is not None and actor is not None:
        catalog.record_change(actor["id"], [f"html:{document_id}"])


@router.get("", response_model=HtmlDocumentList)
def list_html_documents(
    page: int = 1,
    size: int = 10,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> HtmlDocumentList:
    """Return HTML documents newest first."""
    rows, total = store.list_html_documents(page=page, size=min(size, 100))
    return HtmlDocumentList(items=[_list_item(row) for row in rows], total=total)


@router.post("", response_model=HtmlDocument, status_code=201)
def create_html_document(
    body: HtmlDocumentCreate, request: Request, *, store: Annotated[Store, Depends(get_store)]
) -> HtmlDocument:
    """Import an existing HTML file as a document."""
    try:
        row = store.create_html_document(
            body.html_file_id,
            modifier_username=(getattr(request.state, "user", None) or {}).get("username"),
        )
    except FileNotFoundInStore as exc:
        raise HTTPException(status_code=404, detail=f"Unknown file: {exc.args[0]}") from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    _record_library_change(request, row["id"])
    return HtmlDocument(
        review_case_id=row["id"],
        html_file_id=row["html_file_id"],
        html_version=row["html_version"],
        created_at=row["created_at"],
        update_at=row["update_at"],
    )


@router.get("/{html_document_id}", response_model=HtmlDocumentSnapshot)
def get_html_document(
    html_document_id: str, *, store: Annotated[Store, Depends(get_store)]
) -> HtmlDocumentSnapshot:
    """Return an HTML document with its current content and version."""
    try:
        row = store.get_html_document_snapshot(html_document_id)
    except HtmlDocumentNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown HTML document: {html_document_id}"
        ) from None
    return HtmlDocumentSnapshot(**_list_item(row).model_dump(), html=row["html"])


@router.put("/{html_document_id}/html", response_model=HtmlDocumentSnapshot)
def update_html_document(
    html_document_id: str,
    body: HtmlDocumentUpdate,
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> HtmlDocumentSnapshot:
    """Save HTML content on the document."""
    actor = getattr(request.state, "user", None)
    if actor is not None or getattr(request.app.state, "shared_library", None) is not None:
        actor = require_document_actor(request)
        require_document_edit_permission(actor)
    try:
        row = store.update_html_document(
            html_document_id,
            body.html,
            expected_version=body.expected_version,
            lease_id=body.lease_id,
            actor_id=actor["id"] if actor is not None else None,
            modifier_username=actor.get("username") if actor is not None else None,
        )
    except (DocumentSaveConflict, DocumentEditLeaseConflict) as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None
    except HtmlDocumentNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown HTML document: {html_document_id}"
        ) from None
    except InvalidHtml as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    _record_library_change(request, html_document_id)
    return HtmlDocumentSnapshot(**_list_item(row).model_dump(), html=row["html"])


@router.post("/{html_document_id}/edit-lease", response_model=HtmlDocumentEditLease)
def html_document_edit_lease(
    html_document_id: str,
    body: HtmlDocumentEditLeaseRequest,
    *,
    store: Annotated[Store, Depends(get_store)],
    actor: Annotated[dict, Depends(require_document_actor)],
    renew_only: bool = False,
):
    if body.acquire:
        require_document_edit_permission(actor)
    try:
        return store.edit_lease(
            html_document_id,
            actor_id=actor["id"],
            display_name=actor["displayName"],
            lease_id=body.lease_id,
            acquire=body.acquire,
            renew_only=renew_only,
        )
    except HtmlDocumentNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown HTML document: {html_document_id}"
        ) from None


@router.get("/{html_document_id}/edit-lease/events", dependencies=[Depends(require_document_actor)])
def html_document_edit_lease_events(
    html_document_id: str,
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
):
    try:
        watch = store.html_edit_watch(html_document_id)
    except HtmlDocumentNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown HTML document: {html_document_id}"
        ) from None
    return edit_lease_stream(request, watch)


@router.post("/{html_document_id}/edit-lease/hold")
def hold_html_document_edit_lease(
    html_document_id: str,
    body: HtmlDocumentEditLeaseToken,
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
    actor: Annotated[dict, Depends(require_document_actor)],
):
    def renew(current):
        require_document_edit_permission(current)
        return store.edit_lease(
            html_document_id,
            actor_id=current["id"],
            display_name=current["displayName"],
            lease_id=body.lease_id,
            acquire=True,
            renew_only=True,
        )

    return edit_lease_hold_stream(request, actor, renew)


@router.post("/{html_document_id}/edit-lease/release", status_code=204)
def release_html_document_edit_lease(
    html_document_id: str,
    body: HtmlDocumentEditLeaseToken,
    *,
    store: Annotated[Store, Depends(get_store)],
    actor: Annotated[dict, Depends(require_document_actor)],
) -> Response:
    store.release_edit_lease(html_document_id, actor_id=actor["id"], lease_id=body.lease_id)
    return Response(status_code=204)


@router.delete("/{html_document_id}", status_code=204)
def delete_html_document(
    html_document_id: str,
    request: Request,
    *,
    store: Annotated[Store, Depends(get_store)],
) -> Response:
    """Delete an HTML document and its chat and edit lock."""
    try:
        store.delete_html_document(html_document_id)
    except HtmlDocumentNotFound:
        raise HTTPException(
            status_code=404, detail=f"Unknown HTML document: {html_document_id}"
        ) from None
    _record_library_change(request, html_document_id)
    return Response(status_code=204)


def _list_item(row: dict) -> HtmlDocumentListItem:
    return HtmlDocumentListItem(
        review_case_id=row["id"],
        html_file_id=row["html_file_id"],
        html_version=row["html_version"],
        created_at=row["created_at"],
        update_at=row["update_at"],
        html_filename=row["html_filename"],
        display_name=row.get("display_name"),
    )
