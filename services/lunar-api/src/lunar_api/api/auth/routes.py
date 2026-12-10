"""Account HTTP contract; private sessions are carried only in HttpOnly cookies."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from lunar_api.auth import SESSION_COOKIE, public_user
from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import read_body
from lunar_api.storage.database import DATABASE_ERRORS


class AuthRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request):
            try:
                return await handler(request)
            except DATABASE_ERRORS:
                raise ServiceError(503, "登录服务暂不可用，请稍后重试。") from None

        return handle


router = APIRouter(prefix="/api/auth", tags=["users"], route_class=AuthRoute)


async def _body(request, *, required=(), optional=()):
    body = await read_body(request)
    if set(body) - set(required) - set(optional) or set(required) - set(body):
        raise ServiceError(400, "请提交完整且有效的账号信息。")
    return body


def _actor(request):
    actor = getattr(request.state, "user", None)
    if actor is None:
        raise ServiceError(401, "请先登录。")
    return actor


def _session_response(request, session, *, status_code=200):
    service = request.app.state.auth
    response = JSONResponse({"user": public_user(session.user)}, status_code=status_code)
    response.set_cookie(
        SESSION_COOKIE,
        session.token,
        max_age=service.session_hours * 3600,
        expires=session.expires_at,
        httponly=True,
        secure=service.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _client(request):
    return request.client.host if request.client else "local"


@router.get("/status")
async def status(request: Request):
    result = await run_blocking(request.app.state.auth.status)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@router.post("/register", status_code=201)
async def register(request: Request):
    body = await _body(request, required=("username", "password"), optional=("displayName",))
    session = await run_blocking(
        request.app.state.auth.register,
        body["username"],
        body["password"],
        body.get("displayName"),
        client_key=_client(request),
        previous_token=request.cookies.get(SESSION_COOKIE),
    )
    return _session_response(request, session, status_code=201)


@router.post("/login")
async def login(request: Request):
    body = await _body(request, required=("username", "password"))
    session = await run_blocking(
        request.app.state.auth.login,
        body["username"],
        body["password"],
        client_key=_client(request),
        previous_token=request.cookies.get(SESSION_COOKIE),
    )
    return _session_response(request, session)


@router.get("/me")
async def me(request: Request):
    return JSONResponse(
        {"user": public_user(_actor(request))}, headers={"Cache-Control": "no-store"}
    )


@router.post("/logout")
async def logout(request: Request):
    await run_blocking(request.app.state.auth.logout, request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    response.delete_cookie(
        SESSION_COOKIE,
        httponly=True,
        secure=request.app.state.auth.cookie_secure,
        samesite="lax",
        path="/",
    )
    return response


@router.post("/password")
async def password(request: Request):
    body = await _body(request, required=("currentPassword", "newPassword"))
    await run_blocking(
        request.app.state.auth.change_password,
        _actor(request),
        body["currentPassword"],
        body["newPassword"],
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})


@router.get("/users")
async def users(request: Request):
    items = await run_blocking(
        request.app.state.auth.users,
        _actor(request),
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"items": items}, headers={"Cache-Control": "no-store"})


@router.post("/users", status_code=201)
async def create_user(request: Request):
    body = await _body(request, required=("username", "password"), optional=("displayName", "role"))
    user = await run_blocking(
        request.app.state.auth.create_user,
        _actor(request),
        body["username"],
        body["password"],
        body.get("displayName"),
        role=body.get("role", "member"),
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"user": user}, status_code=201, headers={"Cache-Control": "no-store"})


@router.patch("/users/{identifier}")
async def update_user(identifier: str, request: Request):
    body = await _body(request, optional=("active", "role", "displayName"))
    user = await run_blocking(
        request.app.state.auth.update_user,
        _actor(request),
        identifier,
        body,
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"user": user}, headers={"Cache-Control": "no-store"})
