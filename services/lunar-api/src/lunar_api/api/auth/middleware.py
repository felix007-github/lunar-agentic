"""Authenticate every data request before dispatching to an isolated user app."""

from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from lunar_api.common.blocking import run_blocking
from lunar_api.common.limits import RequestSizeLimit
from lunar_api.repositories.search.execution_log import ConversationCreateTiming
from lunar_api.services.auth import SESSION_COOKIE
from lunar_api.storage.database import DATABASE_ERRORS

_PUBLIC = {
    "/api/auth/status": {"GET", "HEAD"},
    "/api/auth/register": {"POST"},
    "/api/auth/login": {"POST"},
    "/api/auth/logout": {"POST"},
}
_DOCUMENTATION = {"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}


class AuthenticationMiddleware:
    def __init__(self, app: ASGIApp, *, auth, tenants, origins):
        self.app = app
        self.auth = auth
        self.tenants = tenants
        self.origins = frozenset(origins)
        self.auth_app = RequestSizeLimit(app, max_bytes=16 * 1024)

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope["path"], scope["method"]
        api = path == "/api" or path.startswith("/api/")
        if method == "OPTIONS" or not (api or path in _DOCUMENTATION):
            return await self.app(scope, receive, send)

        timing = None
        if method == "POST" and path == "/api/legal/conversations":
            timing = ConversationCreateTiming()
            scope.setdefault("state", {})["conversation_create_timing"] = timing

        started = False

        async def private_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                if timing is not None:
                    timing.status_code = message["status"]
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "private, no-store"
                headers["Pragma"] = "no-cache"
                headers.add_vary_header("Cookie")
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)
            if (
                timing is not None
                and message["type"] == "http.response.body"
                and not message.get("more_body")
            ):
                timing.finish()

        if method not in {"GET", "HEAD"} and Headers(scope=scope).get("origin") not in self.origins:
            return await JSONResponse({"error": "请从本平台页面发起操作。"}, status_code=403)(
                scope, receive, private_send
            )

        if method in _PUBLIC.get(path, ()):
            return await self.auth_app(scope, receive, private_send)
        token = Request(scope).cookies.get(SESSION_COOKIE)
        try:
            user = await run_blocking(self.auth.authenticate, token) if token else None
        except DATABASE_ERRORS:
            return await JSONResponse({"error": "登录服务暂不可用，请稍后重试。"}, status_code=503)(
                scope, receive, private_send
            )
        if timing is not None:
            timing.mark("first_auth")
        if user is None:
            return await JSONResponse(
                {"error": "请先登录。", "code": "authentication-required"}, status_code=401
            )(scope, receive, private_send)
        scope.setdefault("state", {})["user"] = user
        if api and not (path == "/api/auth" or path.startswith("/api/auth/")):
            try:
                await self.tenants.application_for(user)
                if timing is not None:
                    timing.mark("workspace")
                # A cold workspace can wait for another initialization and open
                # pools/clients. A logout or account revocation committed while
                # it waited must take effect before the business handler runs.
                user = await run_blocking(self.auth.authenticate, token)
                if timing is not None:
                    timing.mark("reauth")
                if user is None:
                    return await JSONResponse(
                        {"error": "请先登录。", "code": "authentication-required"}, status_code=401
                    )(scope, receive, private_send)
                scope["state"]["user"] = user

                def reauthenticate():
                    return self.auth.authenticate(token)

                scope["state"]["reauthenticate"] = reauthenticate
                return await self.tenants.dispatch(scope, user, receive, private_send)
            except (*DATABASE_ERRORS, OSError, ValueError):
                if started:
                    raise
                return await JSONResponse(
                    {"error": "工作区暂不可用，请稍后重试。"}, status_code=503
                )(scope, receive, private_send)
        return await self.auth_app(scope, receive, private_send)
