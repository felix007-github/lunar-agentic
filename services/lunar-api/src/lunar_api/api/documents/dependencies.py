from collections.abc import Callable

from fastapi import Request
from fastapi.responses import StreamingResponse

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.store import HtmlDocumentNotFound, Store
from lunar_api.services.auth.users import can_edit_documents
from lunar_api.storage.documents.edit_events import EditLeaseWatch, hold_edit_lease

_EDIT_LEASE_HEADERS = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}


def get_store(request: Request) -> Store:
    """The process-wide Store, attached to app.state during app creation."""
    return request.app.state.documents.store


def require_document_actor(request: Request) -> dict:
    actor = getattr(request.state, "user", None)
    if actor is None:
        raise ServiceError(401, "请先登录。")
    return actor


def require_document_edit_permission(actor: dict) -> None:
    if not can_edit_documents(actor):
        raise ServiceError(403, "您的账号暂无文档修改权限。")


def edit_lease_stream(request: Request, watch: EditLeaseWatch | None) -> StreamingResponse:
    events = getattr(request.app.state, "edit_lease_events", None)
    if events is None:
        raise ServiceError(503, "编辑状态暂不可用。")
    return StreamingResponse(
        events.stream(watch),
        media_type="text/event-stream",
        headers=_EDIT_LEASE_HEADERS,
    )


def edit_lease_hold_stream(
    request: Request, actor: dict, renew: Callable[[dict], dict]
) -> StreamingResponse:
    reauthenticate = getattr(request.state, "reauthenticate", None)
    if reauthenticate is None:
        raise ServiceError(503, "编辑状态暂不可用。")

    def pulse() -> bool:
        current = reauthenticate()
        if current is None or (current["id"], current["storagePrefix"]) != (
            actor["id"],
            actor["storagePrefix"],
        ):
            return False
        try:
            return renew(current)["acquired"]
        except HtmlDocumentNotFound:
            return False
        except ServiceError as error:
            if error.status not in (400, 403, 404, 423):
                raise
            return False

    return StreamingResponse(
        hold_edit_lease(pulse), media_type="text/event-stream", headers=_EDIT_LEASE_HEADERS
    )
