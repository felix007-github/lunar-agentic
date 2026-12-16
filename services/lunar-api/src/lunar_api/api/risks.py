"""Authenticated dashboard and review actions for published Data Bank contracts."""

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from lunar_api.api.documents.dependencies import (
    require_document_actor,
    require_document_edit_permission,
)
from lunar_api.common.errors import ServiceError
from lunar_api.services.auth.users import can_edit_documents
from lunar_api.services.risks.dashboard import (
    read_dashboard,
    read_evidence,
    read_processed,
    resolve_review,
    undo_review,
)

router = APIRouter(
    prefix="/api/risks", tags=["risks"], dependencies=[Depends(require_document_actor)]
)
ItemId = Annotated[str, Path(pattern=r"^[0-9a-f]{12}$")]
EvidenceId = Annotated[str, Path(pattern=r"^[0-9a-f]{32}$")]
DocumentVersion = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class ReviewResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: DocumentVersion
    status: Literal["reviewed", "false_positive"]


class UndoReviewResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: DocumentVersion
    processed_at: AwareDatetime = Field(alias="processedAt")


def _index(request: Request):
    library = getattr(request.app.state, "shared_library", None)
    if library is None:
        raise ServiceError(503, "Dashboard 暂不可用。")
    return library.contract_index


def _current_actor(request: Request) -> dict:
    actor = require_document_actor(request)
    reauthenticate = getattr(request.state, "reauthenticate", None)
    current = reauthenticate() if reauthenticate is not None else actor
    if current is None or current["id"] != actor["id"]:
        raise ServiceError(401, "请先登录。")
    return current


def _review_actor(request: Request) -> dict:
    actor = _current_actor(request)
    require_document_edit_permission(actor)
    return actor


@router.get("")
def dashboard(request: Request):
    result = read_dashboard(_index(request), today=date.today())
    can_resolve = can_edit_documents(_current_actor(request))
    for item in result["items"]:
        item["canResolve"] = can_resolve and item["kind"] == "acceptance_payment_review"
    return result


@router.get("/processed")
def processed(request: Request):
    result = read_processed(_index(request))
    can_undo = can_edit_documents(_current_actor(request))
    for item in result["items"]:
        item["canUndo"] = can_undo and any(source["sourceUrl"] for source in item["evidence"])
    return result


@router.get("/items/{item_id}/evidence/{evidence_id}")
def evidence(
    request: Request,
    item_id: ItemId,
    evidence_id: EvidenceId,
    version: Annotated[str, Query(min_length=1, max_length=128)],
):
    result = read_evidence(_index(request), item_id, evidence_id, version)
    _current_actor(request)
    return result


@router.post("/items/{item_id}/evidence/{evidence_id}/resolve", status_code=204)
def resolve(request: Request, item_id: ItemId, evidence_id: EvidenceId, body: ReviewResolution):
    require_document_edit_permission(require_document_actor(request))
    resolve_review(
        _index(request),
        item_id,
        evidence_id,
        body.version,
        status=body.status,
        authorized_actor=lambda: _review_actor(request),
    )
    return Response(status_code=204)


@router.post("/items/{item_id}/evidence/{evidence_id}/undo", status_code=204)
def undo(request: Request, item_id: ItemId, evidence_id: EvidenceId, body: UndoReviewResolution):
    require_document_edit_permission(require_document_actor(request))
    undo_review(
        _index(request),
        item_id,
        evidence_id,
        body.version,
        processed_at=body.processed_at,
        authorize=lambda: _review_actor(request),
    )
    return Response(status_code=204)
