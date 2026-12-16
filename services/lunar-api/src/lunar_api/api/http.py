"""Validate the browser origin and the API's local or HTTPS proxy entry point."""

from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from lunar_api.common.limits import RequestSizeLimit


def configure_http(
    app: FastAPI,
    *,
    port: int = 8000,
    origin: str = "http://127.0.0.1:5100",
    origins=None,
    public_origin: str | None = None,
):
    allowed = list(origins or [origin])
    local_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    public_host = urlsplit(public_origin).netloc if public_origin else None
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
    async def platform_request(request: Request, call_next):
        host = request.headers.get("host", "").lower()
        if public_host is None:
            valid_endpoint = host in local_hosts
        else:
            scheme = request.scope["scheme"]
            local_health = (
                scheme == "http"
                and host in local_hosts
                and request.method == "GET"
                and request.url.path == "/health"
            )
            valid_endpoint = (scheme == "https" and host == public_host) or local_health
        if not valid_endpoint:
            return JSONResponse({"error": "请通过已配置的平台地址访问。"}, status_code=403)
        unsafe = request.method not in ("GET", "HEAD", "OPTIONS")
        supplied = request.headers.get("origin")
        protected = request.url.path == "/api" or request.url.path.startswith("/api/")
        if unsafe and (
            (supplied is not None and supplied not in allowed)
            or (protected and supplied not in allowed)
        ):
            return JSONResponse({"error": "请从本平台页面发起操作。"}, status_code=403)
        return await call_next(request)
