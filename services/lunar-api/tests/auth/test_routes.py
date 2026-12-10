"""Cookie and public response contracts for account HTTP endpoints."""

import psycopg
import pytest
from fastapi import FastAPI, Request
from tests.database import TestClient, database_for

from lunar_api.api.auth import register_routes
from lunar_api.auth import SESSION_COOKIE, AuthService
from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError, error_response

PASSWORD = "Correct horse 123!"


@pytest.fixture
def client(tmp_path):
    app = FastAPI()
    app.state.auth = AuthService(database_for(tmp_path), cookie_secure=True)
    app.add_exception_handler(ServiceError, error_response)

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        request.state.user = await run_blocking(
            app.state.auth.authenticate, request.cookies.get(SESSION_COOKIE)
        )
        return await call_next(request)

    register_routes(app)
    with TestClient(app, base_url="https://127.0.0.1:8000") as value:
        yield value


def test_register_sets_a_private_cookie_and_never_returns_storage_or_password_fields(client):
    assert client.get("/api/auth/status").json()["setupRequired"] is True
    assert client.get("/api/auth/me").status_code == 401
    response = client.post("/api/auth/register", json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 201
    cookie = response.headers["set-cookie"].lower()
    assert all(value in cookie for value in ("httponly", "secure", "samesite=lax", "path=/"))
    assert response.headers["cache-control"] == "no-store"
    assert PASSWORD not in response.text
    assert "storagePrefix" not in response.text
    assert "password_hash" not in response.text
    assert "token" not in response.json()
    assert client.get("/api/auth/me").json() == response.json()
    logged_out = client.post("/api/auth/logout")
    assert logged_out.status_code == 200
    assert SESSION_COOKIE not in client.cookies
    assert client.get("/api/auth/me").status_code == 401


def test_login_invalid_password_and_unknown_account_have_same_public_failure(client):
    client.post("/api/auth/register", json={"username": "admin", "password": PASSWORD})
    client.post("/api/auth/logout")
    first = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    second = client.post("/api/auth/login", json={"username": "missing", "password": "wrong"})
    assert first.status_code == second.status_code == 401
    assert first.json() == second.json() == {"error": "账号或密码错误。"}
    assert "set-cookie" not in first.headers
    assert (
        client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD}).status_code
        == 200
    )


def test_admin_http_management_and_member_access_are_checked_against_database(client):
    client.post("/api/auth/register", json={"username": "admin", "password": PASSWORD})
    created = client.post("/api/auth/users", json={"username": "member", "password": PASSWORD})
    assert created.status_code == 201
    identifier = created.json()["user"]["id"]
    assert len(client.get("/api/auth/users").json()["items"]) == 2
    assert (
        client.patch(f"/api/auth/users/{identifier}", json={"storagePrefix": "other"}).status_code
        == 400
    )
    assert (
        client.patch(f"/api/auth/users/{identifier}", json={"active": "false"}).status_code == 400
    )
    changed = client.patch(f"/api/auth/users/{identifier}", json={"active": False})
    assert changed.status_code == 200
    assert changed.json()["user"]["active"] is False
    client.patch(f"/api/auth/users/{identifier}", json={"active": True})
    client.post("/api/auth/logout")
    assert (
        client.post(
            "/api/auth/login", json={"username": "member", "password": PASSWORD}
        ).status_code
        == 200
    )
    listed = client.get("/api/auth/users")
    assert listed.status_code == 200
    assert len(listed.json()["items"]) == 2
    for account in listed.json()["items"]:
        assert set(account) == {"id", "username", "displayName", "role", "active", "createdAt"}
    assert client.patch(f"/api/auth/users/{identifier}", json={"active": False}).status_code == 403
    assert client.patch(f"/api/auth/users/{identifier}", json={"active": True}).status_code == 403
    assert client.patch(f"/api/auth/users/{identifier}", json={"role": "admin"}).status_code == 403
    assert (
        client.post("/api/auth/users", json={"username": "third", "password": PASSWORD}).status_code
        == 403
    )
    client.post("/api/auth/logout")
    assert client.get("/api/auth/users").status_code == 401


def test_bad_account_payload_is_not_reflected_and_cannot_set_a_role_on_registration(client):
    response = client.post(
        "/api/auth/register", json={"username": "admin", "password": PASSWORD, "role": "admin"}
    )
    assert response.status_code == 400
    assert PASSWORD not in response.text
    invalid = client.post("/api/auth/register", json={"username": "admin", "password": "too-short"})
    assert invalid.status_code == 400
    assert "too-short" not in invalid.text


def test_database_failure_returns_a_safe_authentication_error(client, monkeypatch):
    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError("private database credentials must not reach HTTP")

    monkeypatch.setattr(client.app.state.auth, "login", unavailable)
    response = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert response.status_code == 503
    assert response.json() == {"error": "登录服务暂不可用，请稍后重试。"}
    assert "credentials" not in response.text


def test_admin_http_creation_rejects_a_cookie_revoked_after_request_authentication(
    client, monkeypatch
):
    client.post("/api/auth/register", json={"username": "admin", "password": PASSWORD})
    service = client.app.state.auth
    create_user = service.create_user

    def revoked(actor, *args, current_token, **kwargs):
        service.logout(current_token)
        return create_user(actor, *args, current_token=current_token, **kwargs)

    monkeypatch.setattr(service, "create_user", revoked)
    response = client.post("/api/auth/users", json={"username": "member", "password": PASSWORD})
    assert response.status_code == 401
    assert service.repository.count() == 1
    assert client.get("/api/auth/me").status_code == 401
