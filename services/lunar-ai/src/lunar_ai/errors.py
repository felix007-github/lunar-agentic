"""Safe errors crossing the internal service boundary."""


class AIServiceError(Exception):
    def __init__(self, status: int, code: str, message: str, *, details=None):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message
        self.details = details if isinstance(details, dict) else {}

    def as_dict(self):
        return {
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }
