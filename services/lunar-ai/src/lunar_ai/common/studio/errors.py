from lunar_ai.errors import AIServiceError


class ServiceError(AIServiceError):
    """Only this bounded public message is returned to clients."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(status, code, message)


def stale_index() -> ServiceError:
    return ServiceError(
        409, "retrieval-index-stale", "The retrieval index is unavailable or stale."
    )
