"""Public entry authentication, cookie boundaries and real per-user dispatch."""

import asyncio
import json
import re
from contextlib import closing

import httpx
import psycopg
import pytest
from fastapi.routing import APIRoute
from psycopg import sql

from lunar_api.app import create_app
from lunar_api.auth import SESSION_COOKIE
from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from tests.database import Store, TestClient, database_for

ORIGIN = "http://127.0.0.1:5100"
PASSWORD = "Boundary test password 123!"


class OfflineTools:
    url = "http://tools.invalid"

    async def manifest(self):
        raise ServiceError(503, "No external tool service is used by authentication tests.")


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@pytest.fixture
def environment(tmp_path, monkeypatch):
    database = database_for(tmp_path / "auth-boundary-database")
    assert database.schema_prefix.startswith("test_case_")
    settings = Settings(data_dir=tmp_path / "files", env_file=None, environ={})
    app = create_app(settings, overrides={"database": database, "tools_client": OfflineTools()})
    send = httpx.AsyncClient.send

    async def local_only(client, request, *args, **kwargs):
        if not isinstance(client._transport, httpx.ASGITransport):
            raise AssertionError("Boundary tests must not call models or an external HTTP service")
        return await send(client, request, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", local_only)
    yield app, settings, database
    # Only namespaces allocated by registrations in this isolated auth schema are removed.
    # The normal registry owns the test_case_* namespace and will clean it afterward.
    with closing(app.state.auth.repository.connect()) as connection:
        prefixes = [
            row[0]
            for row in connection.execute("SELECT storage_prefix FROM users")
            if row[0] != database.schema_prefix
        ]
    with psycopg.connect(database.dsn, autocommit=True) as connection:
        for prefix in prefixes:
            assert re.fullmatch(r"user_[0-9a-f]{24}", prefix)
            schemas = connection.execute(
                "SELECT nspname FROM pg_namespace WHERE left(nspname,%s)=%s",
                (len(prefix) + 1, prefix + "_"),
            ).fetchall()
            for (name,) in schemas:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def register(client, username="owner"):
    response = client.post(
        "/api/auth/register",
        json={"username": username, "password": PASSWORD},
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 201, response.text
    return response.json()["user"]


def assert_private(response):
    directives = {part.strip().lower() for part in response.headers["cache-control"].split(",")}
    assert {"private", "no-store"} <= directives
    assert "cookie" in response.headers["vary"].lower()
    assert response.headers["x-content-type-options"] == "nosniff"


def test_health_and_initial_registration_status_do_not_open_business_resources(environment):
    app, settings, _database = environment
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health").status_code == 200
        status = client.get("/api/auth/status")
        assert status.status_code == 200
        assert status.json() == {"setupRequired": True, "registrationEnabled": True}
        assert_private(status)
        assert app.state.tenants._applications == {}
        assert not settings.paths["documents"].exists()


def test_local_admin_is_seeded_only_at_startup_and_can_log_in_with_existing_data(environment):
    app, settings, database = environment
    settings.auth_local_admin = True
    assert app.state.auth.repository.count() == 0
    original = Store(settings.paths["documents"], database=database)
    pdf, _ = original.save_file("original.pdf", "application/pdf", b"%PDF-1.4 private original")
    html, _ = original.save_file("original.html", "text/html", b"<p>Original private document</p>")
    original.create_review_case(pdf["id"], html["id"])
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/auth/status").json()["setupRequired"] is False
        assert app.state.auth.repository.count() == 1
        assert app.state.tenants._applications == {}
        with closing(app.state.auth.repository.connect()) as connection:
            assert connection.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
        assert client.get("/api/review-cases").status_code == 401
        response = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "Abc123"},
            headers={"Origin": ORIGIN},
        )
        assert response.status_code == 200, response.text
        assert response.json()["user"]["username"] == "admin"
        assert response.json()["user"]["role"] == "admin"
        assert_private(response)
        assert client.get("/api/review-cases").json()["total"] == 1
        assert (
            client.get(f"/api/files/{html['id']}/download").content
            == b"<p>Original private document</p>"
        )


def test_all_business_methods_downloads_exports_streams_and_docs_require_login(environment):
    app, settings, _database = environment
    public = {
        "/health",
        "/api/auth/status",
        "/api/auth/register",
        "/api/auth/login",
        "/api/auth/logout",
    }
    targets = {
        (method, re.sub(r"\{[^}]+\}", "private-resource", route.path))
        for route in app.routes
        if isinstance(route, APIRoute) and route.path not in public
        for method in route.methods - {"OPTIONS"}
    }
    targets |= {
        ("GET", path)
        for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect", "/api/unknown")
    }
    # This verifies the named high-risk boundaries even if route registration changes.
    targets |= {
        ("GET", "/api/files/private-file/download"),
        ("GET", "/api/citations/documents/private-document/export"),
        ("GET", "/api/legal/chat/requests/private-request/run"),
        ("GET", "/api/ai-editor/runs/private-run"),
        ("GET", "/api/ai-editor/retrieval/index/private-upload/events"),
        ("POST", "/api/ai-editor/retrieval/search"),
        ("POST", "/api/legal/chat"),
    }
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        for method, path in sorted(targets):
            response = client.request(
                method,
                path,
                headers={"Origin": ORIGIN, "Accept": "text/event-stream"},
                **({"json": {}} if method not in {"GET", "HEAD"} else {}),
            )
            assert response.status_code == 401, (method, path, response.text)
            if method != "HEAD":
                assert response.json()["code"] == "authentication-required"
            assert response.headers["content-type"].startswith("application/json")
            assert_private(response)
        assert app.state.tenants._applications == {}
        assert not settings.paths["documents"].exists()


@pytest.mark.parametrize("origin", [ORIGIN, "http://localhost:5100"])
def test_allowed_frontends_can_read_401_and_complete_preflight(environment, origin):
    app, _settings, _database = environment
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        denied = client.get("/api/review-cases", headers={"Origin": origin})
        assert denied.status_code == 401
        assert denied.headers["access-control-allow-origin"] == origin
        assert denied.headers["access-control-allow-credentials"] == "true"
        assert_private(denied)
        preflight = client.options(
            "/api/files",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize("origin", [None, "null", "https://untrusted.example"])
def test_unsafe_auth_and_business_requests_reject_missing_or_untrusted_origin(environment, origin):
    app, _settings, _database = environment
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        user = register(client)
        headers = {"Origin": origin} if origin is not None else {}
        for path in (
            "/api/auth/login",
            "/api/auth/register",
            "/api/auth/password",
            "/api/files",
            "/api/legal/conversations",
            "/api/citations/documents",
            "/api/ai-editor/chat",
            "/api/ai-editor/retrieval/index/start",
        ):
            response = client.post(
                path, json={"username": "intruder", "password": PASSWORD}, headers=headers
            )
            assert response.status_code == 403, (origin, path, response.text)
            assert PASSWORD not in response.text
        assert app.state.auth.repository.count() == 1
        assert client.get("/api/auth/me").json()["user"]["id"] == user["id"]
        assert app.state.tenants._applications == {}


def test_forged_expired_and_logged_out_cookies_never_reach_business_data(environment):
    app, _settings, _database = environment
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        register(client)
        token = client.cookies[SESSION_COOKIE]
        client.cookies.clear()
        for candidate in ("malformed-cookie", "x" * 43):
            denied = client.get(
                "/api/review-cases", headers={"Cookie": f"{SESSION_COOKIE}={candidate}"}
            )
            assert denied.status_code == 401
            assert_private(denied)
        valid_cookie = {"Cookie": f"{SESSION_COOKIE}={token}"}
        assert client.get("/api/auth/me", headers=valid_cookie).status_code == 200
        logged_out = client.post("/api/auth/logout", headers={**valid_cookie, "Origin": ORIGIN})
        assert logged_out.status_code == 200
        assert_private(logged_out)
        replayed = client.get("/api/review-cases", headers=valid_cookie)
        assert replayed.status_code == 401
        assert_private(replayed)
        logged_in = client.post(
            "/api/auth/login",
            json={"username": "owner", "password": PASSWORD},
            headers={"Origin": ORIGIN},
        )
        assert logged_in.status_code == 200
        with app.state.auth.repository.transaction() as connection:
            connection.execute(
                "UPDATE sessions SET expires_at=CURRENT_TIMESTAMP-INTERVAL '1 minute'"
            )
        expired = client.get("/api/review-cases")
        assert expired.status_code == 401
        assert_private(expired)
        assert app.state.tenants._applications == {}


@pytest.mark.parametrize("declared_length", [True, False])
def test_auth_requests_over_16k_are_rejected_without_reflecting_passwords(
    environment, declared_length
):
    app, _settings, _database = environment
    secret = "private-password-marker-" * 1000
    body = json.dumps({"username": "intruder", "password": secret}).encode()
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        register(client)
        for path in ("/api/auth/login", "/api/auth/register", "/api/auth/password"):
            response = client.post(
                path,
                content=body if declared_length else iter((body[:9000], body[9000:])),
                headers={"Origin": ORIGIN, "Content-Type": "application/json"},
            )
            assert response.status_code == 413, (path, response.text)
            assert "private-password-marker" not in response.text
            assert_private(response)
        assert app.state.auth.repository.count() == 1


@pytest.mark.anyio
@pytest.mark.parametrize("revocation", ["logout", "disabled", "expired"])
async def test_session_revoked_during_workspace_initialization_cannot_create_data(
    environment, monkeypatch, revocation
):
    app, _settings, _database = environment
    entered, release = asyncio.Event(), asyncio.Event()
    application_for = app.state.tenants.application_for
    waiting = False
    member_id = None

    async def delayed_application_for(user):
        nonlocal waiting
        if user["id"] == member_id and not waiting:
            waiting = True
            entered.set()
            await release.wait()
        return await application_for(user)

    monkeypatch.setattr(app.state.tenants, "application_for", delayed_application_for)
    async with app.router.lifespan_context(app):
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8000",
                headers={"Origin": ORIGIN},
            ) as owner,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://127.0.0.1:8000",
                headers={"Origin": ORIGIN},
            ) as member,
        ):
            first = await owner.post(
                "/api/auth/register", json={"username": "owner", "password": PASSWORD}
            )
            second = await member.post(
                "/api/auth/register", json={"username": "member", "password": PASSWORD}
            )
            assert first.status_code == second.status_code == 201
            member_id = second.json()["user"]["id"]
            pending = asyncio.create_task(member.post("/api/legal/conversations", json={}))
            try:
                await asyncio.wait_for(entered.wait(), timeout=10)
                if revocation == "logout":
                    assert (await member.post("/api/auth/logout")).status_code == 200
                elif revocation == "disabled":
                    assert (
                        await owner.patch(f"/api/auth/users/{member_id}", json={"active": False})
                    ).status_code == 200
                else:
                    with app.state.auth.repository.transaction() as connection:
                        connection.execute(
                            "UPDATE sessions SET expires_at=CURRENT_TIMESTAMP-INTERVAL '1 minute' "
                            "WHERE user_id=?",
                            (member_id,),
                        )
            finally:
                release.set()
            response = await asyncio.wait_for(pending, timeout=20)
            assert response.status_code == 401, response.text
            assert response.json()["code"] == "authentication-required"
            assert_private(response)
            private_app = app.state.tenants._applications[member_id]
            assert private_app.state.search.repository.conversations() == []


@pytest.mark.anyio
async def test_parallel_real_cookie_sessions_keep_private_data_and_ignore_namespace_inputs(
    environment,
):
    app, settings, database = environment
    original = Store(settings.paths["documents"], database=database)
    pdf, _ = original.save_file(
        "original.pdf", "application/pdf", b"%PDF-1.4 original private file"
    )
    html, _ = original.save_file("original.html", "text/html", b"<p>Original private HTML</p>")
    original.create_review_case(pdf["id"], html["id"])
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with (
            httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1:8000", headers={"Origin": ORIGIN}
            ) as owner,
            httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1:8000", headers={"Origin": ORIGIN}
            ) as member,
        ):
            first = await owner.post(
                "/api/auth/register", json={"username": "owner", "password": PASSWORD}
            )
            second = await member.post(
                "/api/auth/register", json={"username": "member", "password": PASSWORD}
            )
            assert first.status_code == second.status_code == 201
            first_user, second_user = first.json()["user"], second.json()["user"]
            assert first_user["role"] == "admin" and second_user["role"] == "member"
            assert "storagePrefix" not in first.text and "storagePrefix" not in second.text
            logins = await asyncio.gather(
                owner.post("/api/auth/login", json={"username": "owner", "password": PASSWORD}),
                member.post("/api/auth/login", json={"username": "member", "password": PASSWORD}),
            )
            assert [response.status_code for response in logins] == [200, 200]
            assert [response.json()["user"]["id"] for response in logins] == [
                first_user["id"],
                second_user["id"],
            ]
            first_chat, second_chat = await asyncio.gather(
                owner.post("/api/legal/conversations", json={}),
                member.post("/api/legal/conversations", json={}),
            )
            assert first_chat.status_code == second_chat.status_code == 200
            first_id, second_id = first_chat.json()["id"], second_chat.json()["id"]
            await asyncio.gather(
                owner.patch(f"/api/legal/conversations/{first_id}", json={"title": "Owner only"}),
                member.patch(
                    f"/api/legal/conversations/{second_id}", json={"title": "Member only"}
                ),
            )
            cases = await asyncio.gather(
                owner.get("/api/review-cases"), member.get("/api/review-cases")
            )
            assert [response.json()["total"] for response in cases] == [1, 0]
            download = await owner.get(f"/api/files/{html['id']}/download")
            assert download.status_code == 200
            assert download.content == b"<p>Original private HTML</p>"
            assert_private(download)
            assert (await member.get(f"/api/files/{html['id']}/download")).status_code == 404
            for _ in range(5):
                identities = await asyncio.gather(
                    owner.get("/api/auth/me"),
                    member.get("/api/auth/me"),
                    owner.get(f"/api/legal/conversations/{first_id}"),
                    member.get(f"/api/legal/conversations/{second_id}"),
                )
                assert identities[0].json()["user"]["id"] == first_user["id"]
                assert identities[1].json()["user"]["id"] == second_user["id"]
                assert identities[2].json()["title"] == "Owner only"
                assert identities[3].json()["title"] == "Member only"
            attack = {
                "storagePrefix": database.schema_prefix,
                "schema": database.schema_prefix,
                "userId": first_user["id"],
            }
            spoof_headers = {
                "X-User-Id": first_user["id"],
                "X-Storage-Prefix": database.schema_prefix,
            }
            denied = await member.get(
                f"/api/legal/conversations/{first_id}", params=attack, headers=spoof_headers
            )
            assert denied.status_code == 404
            state = await member.get("/api/legal/state", params=attack, headers=spoof_headers)
            assert [row["id"] for row in state.json()["conversations"]] == [second_id]
            assert (await owner.get(f"/api/legal/conversations/{second_id}")).status_code == 404
            created = await member.post("/api/legal/conversations", json=attack)
            assert created.status_code == 200
            assert (
                await owner.get(f"/api/legal/conversations/{created.json()['id']}")
            ).status_code == 404
            assert len((await owner.get("/api/auth/users")).json()["items"]) == 2
            listed = await member.get("/api/auth/users")
            assert listed.status_code == 200
            assert len(listed.json()["items"]) == 2
            assert set(app.state.tenants._applications) == {first_user["id"], second_user["id"]}
