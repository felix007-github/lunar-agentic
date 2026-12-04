from fastapi import Request

from ...documents.storage import Store


def get_store(request: Request) -> Store:
    """The process-wide Store, attached to app.state during app creation."""
    return request.app.state.documents.store
