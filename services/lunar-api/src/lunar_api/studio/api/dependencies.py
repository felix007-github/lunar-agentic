from typing import Annotated, Any

from fastapi import Body, Depends, Request

from ..core.errors import ServiceError
from ..services.retrieval import HybridRetrieval


def get_retrieval(request: Request) -> HybridRetrieval | None:
    return request.app.state.studio.retrieval


def require_retrieval(service: HybridRetrieval | None) -> HybridRetrieval:
    if service is None:
        raise ServiceError(503, "retrieval-unavailable", "Hybrid retrieval is not configured.")
    return service


RetrievalDependency = Annotated[HybridRetrieval | None, Depends(get_retrieval)]
JsonBody = Annotated[Any, Body()]
