from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from lunar_api.common.studio.errors import ServiceError


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ServiceError)
    async def service_error(_request: Request, error: ServiceError):
        return JSONResponse(
            status_code=error.status,
            content={
                "error": {"code": error.code, "message": error.message},
            },
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError):
        # Do not echo document content, credentials or Pydantic's raw input.
        path = _request.url.path
        code = (
            "invalid-retrieval-request"
            if "/retrieval/" in path
            else "invalid-chat-request"
            if "/documents/" in path
            else "invalid-request"
        )
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": code,
                    "message": "The request is invalid.",
                    "issues": [
                        {"path": ".".join(map(str, issue["loc"][1:])), "message": issue["msg"]}
                        for issue in error.errors()[:50]
                    ],
                }
            },
        )

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, error: HTTPException):
        if error.status_code == 413:
            return JSONResponse(
                status_code=413,
                content={
                    "error": {
                        "code": "request-too-large",
                        "message": "Request body exceeds the size limit.",
                    }
                },
            )
        return JSONResponse(status_code=error.status_code, content={"detail": error.detail})
