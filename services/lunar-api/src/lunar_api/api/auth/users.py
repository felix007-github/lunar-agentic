"""Authenticated user directory and administrator account operations."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from lunar_api.api.auth.http import AuthRoute, read_account_body, require_actor
from lunar_api.common.blocking import run_blocking
from lunar_api.services.auth import SESSION_COOKIE

router = APIRouter(route_class=AuthRoute)


@router.get("/users")
async def users(request: Request):
    items = await run_blocking(
        request.app.state.auth.users,
        require_actor(request),
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"items": items}, headers={"Cache-Control": "no-store"})


@router.post("/users", status_code=201)
async def create_user(request: Request):
    body = await read_account_body(
        request, required=("username", "password"), optional=("displayName", "role")
    )
    user = await run_blocking(
        request.app.state.auth.create_user,
        require_actor(request),
        body["username"],
        body["password"],
        body.get("displayName"),
        role=body.get("role", "member"),
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"user": user}, status_code=201, headers={"Cache-Control": "no-store"})


@router.patch("/users/{identifier}")
async def update_user(identifier: str, request: Request):
    body = await read_account_body(
        request, optional=("active", "role", "displayName", "documentPermission", "newPassword")
    )
    user = await run_blocking(
        request.app.state.auth.update_user,
        require_actor(request),
        identifier,
        body,
        current_token=request.cookies.get(SESSION_COOKIE),
    )
    return JSONResponse({"user": user}, headers={"Cache-Control": "no-store"})
