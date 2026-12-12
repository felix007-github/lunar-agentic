"""Authentication HTTP contract; private sessions are carried in HttpOnly cookies."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from lunar_api.api.auth.http import AuthRoute, read_account_body, require_actor
from lunar_api.api.auth.users import router as users_router
from lunar_api.common.blocking import run_blocking
from lunar_api.services.auth import SESSION_COOKIE, public_user

router = APIRouter(prefix="/api/auth", tags=["users"], route_class=AuthRoute)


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
    body = await read_account_body(
        request, required=("username", "password"), optional=("displayName",)
    )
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
    body = await read_account_body(request, required=("username", "password"))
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
        {"user": public_user(require_actor(request))}, headers={"Cache-Control": "no-store"}
    )


@router.post("/session/renew")
async def renew_session(request: Request):
    session = await run_blocking(
        request.app.state.auth.renew_session,
        require_actor(request),
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return _session_response(request, session)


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
    body = await read_account_body(request, required=("currentPassword", "newPassword"))
    await run_blocking(
        request.app.state.auth.change_password,
        require_actor(request),
        body["currentPassword"],
        body["newPassword"],
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})


router.include_router(users_router)
