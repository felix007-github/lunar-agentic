"""One local HTTP policy shared by the application and module test harnesses."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from lunar_api.common.limits import RequestSizeLimit


def configure_http(
    app: FastAPI, *, port: int = 8000, origin: str = "http://127.0.0.1:5100", origins=None
):
    allowed = list(origins or [origin])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-Chat-Turn-Id", "X-Agent-Run-Id"],
        expose_headers=["X-Agent-Run-Id"],
    )
    app.add_middleware(RequestSizeLimit)

    @app.middleware("http")
    async def local_request(request: Request, call_next):
        if request.headers.get("host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return JSONResponse({"error": "请通过本地业务服务地址访问。"}, status_code=403)
        unsafe = request.method not in ("GET", "HEAD", "OPTIONS")
        supplied = request.headers.get("origin")
        protected = request.url.path == "/api" or request.url.path.startswith("/api/")
        if unsafe and (
            (supplied is not None and supplied not in allowed)
            or (protected and supplied not in allowed)
        ):
            return JSONResponse({"error": "仅允许本地页面发起操作。"}, status_code=403)
        return await call_next(request)
