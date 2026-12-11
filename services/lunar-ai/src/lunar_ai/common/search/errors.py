"""Safe engine failures independent of business HTTP handling."""

from lunar_ai.errors import AIServiceError


class ServiceError(AIServiceError):
    def __init__(self, status: int, message: str):
        super().__init__(status, "invalid-ai-output", message)
