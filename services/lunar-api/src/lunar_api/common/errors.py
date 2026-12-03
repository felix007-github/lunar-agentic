"""Shared service errors with the existing public JSON envelope."""

from fastapi import Request
from fastapi.responses import JSONResponse


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        super().__init__(message)


async def error_response(_request: Request, error: ServiceError):
    return JSONResponse({"error": error.message}, status_code=error.status)
