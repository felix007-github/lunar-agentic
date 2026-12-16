"""Cookie and public response contracts for account HTTP endpoints."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.cookies import SimpleCookie

import psycopg
import pytest
from fastapi import FastAPI, Request
from tests.database import TestClient, database_for

from lunar_api.api.auth import register_routes
from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError, error_response
from lunar_api.services.auth.service import SESSION_COOKIE, AuthService

PASSWORD = "Correct horse 123!"


@pytest.fixture
def client(tmp_path, request):
    app = FastAPI()
    app.state.auth = AuthService(
        database_for(tmp_path),
        cookie_secure=True,
        registration_enabled=getattr(request, "param", True),
    )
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
    assert response.json()["user"]["documentPermission"] == "edit"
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


@pytest.mark.parametrize("client", [False], indirect=True)
def test_closed_registration_only_allows_administrator_provisioning(client):
    auth = client.app.state.auth
    outsider = {"username": "outsider", "password": PASSWORD}
    assert client.get("/api/auth/status").json() == {
        "setupRequired": True,
        "registrationEnabled": False,
    }
    denied = client.post("/api/auth/register", json=outsider)
    assert denied.status_code == 403
    assert "set-cookie" not in denied.headers
    assert auth.repository.count() == 0
    assert client.post("/api/auth/users", json=outsider).status_code == 401

    admin = auth.initialize_first_admin("team-admin", PASSWORD)
    assert admin["role"] == "admin"
    assert auth.repository.by_username("team-admin")["storage_prefix"] == (
        auth.repository.database.schema_prefix
    )
    assert client.get("/api/auth/me").status_code == 401
    assert auth.initialize_first_admin("outsider", PASSWORD) is None
    assert client.get("/api/auth/status").json() == {
        "setupRequired": False,
        "registrationEnabled": False,
    }
    assert client.post("/api/auth/register", json=outsider).status_code == 403

    login = client.post("/api/auth/login", json={"username": "team-admin", "password": PASSWORD})
    assert login.status_code == 200
    assert login.json()["user"] == admin
    member = {"username": "teammate", "password": PASSWORD}
    created = client.post("/api/auth/users", json=member)
    assert created.status_code == 201
    assert created.json()["user"]["role"] == "member"
    assert client.post("/api/auth/login", json=member).status_code == 200
    assert client.post("/api/auth/users", json=outsider).status_code == 403
    assert auth.repository.count() == 2


def test_activity_renewal_extends_the_same_cookie_and_database_expiry(client, monkeypatch):
    now = [datetime.now(UTC).replace(microsecond=0)]
    auth = client.app.state.auth
    monkeypatch.setattr(auth, "_clock", lambda: now[0])
    path = "/api/auth/session/renew"
    assert client.post(path).status_code == 401
    registered = client.post("/api/auth/register", json={"username": "admin", "password": PASSWORD})
    assert registered.status_code == 201
    token = client.cookies[SESSION_COOKIE]
    initial_expiry = now[0] + timedelta(hours=24)

    now[0] += timedelta(hours=23)
    validated = client.get("/api/auth/me")
    assert validated.status_code == 200
    assert "set-cookie" not in validated.headers
    with closing(auth.repository.connect()) as db:
        assert db.execute("SELECT expires_at FROM sessions").fetchone()[0] == initial_expiry

    renewed = client.post(path)
    assert renewed.status_code == 200
    assert renewed.json() == registered.json()
    assert token not in renewed.text
    cookie = SimpleCookie(renewed.headers["set-cookie"])[SESSION_COOKIE]
    assert cookie.value == client.cookies[SESSION_COOKIE] == token
    assert cookie["max-age"] == "86400"
    assert cookie["httponly"] and cookie["secure"] and cookie["samesite"] == "lax"
    expires = parsedate_to_datetime(cookie["expires"])
    assert expires == now[0] + timedelta(hours=24)
    with closing(auth.repository.connect()) as db:
        assert [row[0] for row in db.execute("SELECT expires_at FROM sessions")] == [expires]

    now[0] = initial_expiry
    assert client.get("/api/auth/me").status_code == 200
    now[0] = expires
    expired = client.post(path)
    assert expired.status_code == 401
    assert "set-cookie" not in expired.headers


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
    assert created.json()["user"]["documentPermission"] == "read"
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
        assert set(account) == {
            "id",
            "username",
            "displayName",
            "role",
            "documentPermission",
            "active",
            "createdAt",
        }
    assert client.patch(f"/api/auth/users/{identifier}", json={"active": False}).status_code == 403
    assert client.patch(f"/api/auth/users/{identifier}", json={"active": True}).status_code == 403
    assert client.patch(f"/api/auth/users/{identifier}", json={"role": "admin"}).status_code == 403
    assert (
        client.post("/api/auth/users", json={"username": "third", "password": PASSWORD}).status_code
        == 403
    )
    client.post("/api/auth/logout")
    assert client.get("/api/auth/users").status_code == 401


def test_only_admin_can_change_document_permission_and_existing_session_observes_it(client):
    admin = client.post("/api/auth/register", json={"username": "admin", "password": PASSWORD})
    administrator = admin.json()["user"]
    with TestClient(client.app, base_url=str(client.base_url)) as member:
        created = member.post(
            "/api/auth/register", json={"username": "member", "password": PASSWORD}
        )
        user = created.json()["user"]
        assert user["documentPermission"] == "read"
        original_session = member.cookies.get(SESSION_COOKIE)
        path = f"/api/auth/users/{user['id']}"
        for value in ("Edit", " edit ", "write", True, None, []):
            assert client.patch(path, json={"documentPermission": value}).status_code == 400
        assert (
            client.patch(
                f"/api/auth/users/{administrator['id']}", json={"documentPermission": "read"}
            ).status_code
            == 400
        )
        assert client.get("/api/auth/me").json()["user"]["documentPermission"] == "edit"
        assert member.patch(path, json={"documentPermission": "edit"}).status_code == 403

        for permission in ("edit", "read"):
            changed = client.patch(path, json={"documentPermission": permission})
            assert changed.status_code == 200, changed.text
            assert changed.json()["user"]["documentPermission"] == permission
            assert member.get("/api/auth/me").json()["user"]["documentPermission"] == permission
            assert member.cookies.get(SESSION_COOKIE) == original_session
        assert member.patch(path, json={"documentPermission": "edit"}).status_code == 403


def test_bad_account_payload_is_not_reflected_and_cannot_set_a_role_on_registration(client):
    response = client.post(
        "/api/auth/register", json={"username": "admin", "password": PASSWORD, "role": "admin"}
    )
    assert response.status_code == 400
    assert PASSWORD not in response.text
    assert (
        client.post(
            "/api/auth/register",
            json={"username": "admin", "password": PASSWORD, "documentPermission": "edit"},
        ).status_code
        == 400
    )
    invalid = client.post("/api/auth/register", json={"username": "admin", "password": "short"})
    assert invalid.status_code == 400
    assert "short" not in invalid.text


def test_account_password_writes_require_six_characters_and_only_admin_can_reset(client):
    short = "甲乙丙丁戊"
    initial = "甲乙丙丁戊己"
    changed = "庚辛壬癸子丑"
    reset = "寅卯辰巳午未"
    for path, username in (("/api/auth/register", "admin"), ("/api/auth/users", "member")):
        assert client.post(path, json={"username": username, "password": short}).status_code == 400
        created = client.post(path, json={"username": username, "password": initial})
        assert created.status_code == 201

    path = f"/api/auth/users/{created.json()['user']['id']}"
    with TestClient(client.app, base_url=str(client.base_url)) as member:
        assert (
            member.post(
                "/api/auth/login", json={"username": "member", "password": initial}
            ).status_code
            == 200
        )
        for new_password, status in ((short, 400), (changed, 200)):
            response = member.post(
                "/api/auth/password", json={"currentPassword": initial, "newPassword": new_password}
            )
            assert response.status_code == status
            assert new_password not in response.text
        assert member.patch(path, json={"newPassword": reset}).status_code == 403

        invalid = client.patch(path, json={"displayName": "Renamed", "newPassword": short})
        assert invalid.status_code == 400
        assert short not in invalid.text
        unchanged = member.get("/api/auth/me")
        assert unchanged.status_code == 200
        assert unchanged.json()["user"]["displayName"] == "member"
        assert (
            member.post(
                "/api/auth/login", json={"username": "member", "password": changed}
            ).status_code
            == 200
        )

        updated = client.patch(path, json={"displayName": "Renamed", "newPassword": reset})
        assert updated.status_code == 200
        assert updated.json()["user"]["displayName"] == "Renamed"
        assert reset not in updated.text
        assert member.get("/api/auth/me").status_code == 401
        for candidate, status in ((changed, 401), (reset, 200)):
            response = member.post(
                "/api/auth/login", json={"username": "member", "password": candidate}
            )
            assert response.status_code == status
        assert client.get("/api/auth/me").status_code == 200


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
