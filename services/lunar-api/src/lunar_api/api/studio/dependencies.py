from typing import Annotated, Any

from fastapi import Body, Depends, Request

from lunar_api.common.studio.errors import ServiceError
from lunar_api.integrations.studio.retrieval import RemoteRetrieval


def get_retrieval(request: Request) -> RemoteRetrieval | None:
    return request.app.state.studio.retrieval


def require_retrieval(service: RemoteRetrieval | None) -> RemoteRetrieval:
    if service is None:
        raise ServiceError(503, "retrieval-unavailable", "Hybrid retrieval is not configured.")
    return service


RetrievalDependency = Annotated[RemoteRetrieval | None, Depends(get_retrieval)]
JsonBody = Annotated[Any, Body()]
