"""Public entry authentication, cookie boundaries and real per-user dispatch."""

import asyncio
import json
import re
import time
from contextlib import asynccontextmanager, closing
from uuid import uuid4

import httpx
import psycopg
import pytest
from fastapi.routing import APIRoute
from psycopg import sql
from tests.database import Store, TestClient, database_for

from lunar_api.app import create_app
from lunar_api.common.execution_log import LOGGER_NAME
from lunar_api.config import Settings
from lunar_api.services.auth.service import SESSION_COOKIE
from lunar_api.storage import risk_reminders
from lunar_api.storage.documents import edit_events
from lunar_api.storage.risk_reminders import publish_reminder_change

ORIGIN = "http://127.0.0.1:5100"
PASSWORD = "Boundary test password 123!"


class OfflineSearchProvider:
    endpoint = ""

    def public(self):
        return {"configured": False}


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@pytest.fixture
def environment(tmp_path, monkeypatch):
    database = database_for(tmp_path / "auth-boundary-database")
    assert database.schema_prefix.startswith("test_case_")
    settings = Settings(data_dir=tmp_path / "files", env_file=None, environ={})
    app = create_app(
        settings,
        overrides={
            "database": database,
            "search_provider": OfflineSearchProvider(),
        },
    )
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


def test_library_index_status_and_retry_use_current_session_and_permissions(environment):
    app, _settings, _database = environment

    class PreindexClient:
        async def call(self, _operation, _payload, **_options):
            return {"status": "failed"}

    app.state.shared_library.preindex.client = PreindexClient()
    headers = {"Origin": ORIGIN}
    status_path = "/api/library/index-status"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert (
            client.post(status_path, headers=headers, json={"itemIds": ["0" * 12]}).status_code
            == 401
        )
        register(client, "index-owner")
        assert (
            client.post(
                status_path, headers=headers, json={"itemIds": ["private-path"]}
            ).status_code
            == 422
        )
        uploaded = client.post(
            "/api/library/files",
            headers=headers,
            files={"files": ("index.html", b"<p>Index fixture</p>", "text/html")},
            data={"document_type": "contract"},
        )
        assert uploaded.status_code == 201
        item_id = uploaded.json()["items"][0]["id"]
        query = {"itemIds": [item_id, "0" * 12]}
        deadline = time.monotonic() + 8
        while True:
            read = client.post(status_path, headers=headers, json=query)
            assert read.status_code == 200
            if read.json() == {"statuses": {item_id: "failed"}}:
                break
            assert time.monotonic() < deadline, read.json()
            time.sleep(0.05)

        owner_cookies = dict(client.cookies)
        client.cookies.clear()
        register(client, "index-reader")
        assert client.post(status_path, headers=headers, json=query).json() == read.json()
        retry_path = f"/api/library/items/{item_id}/index-retry"
        assert client.post(retry_path, headers=headers).status_code == 403
        client.cookies.clear()
        client.cookies.update(owner_cookies)
        retry = client.post(retry_path, headers=headers)
        assert retry.status_code == 202 and retry.json() == {"status": "queued"}


def test_assistant_scopes_search_to_one_shared_item(environment, monkeypatch):
    app, _settings, _database = environment
    quote = "项目验收以正式签收单为准，必须由交付团队保存副本。"
    observed = []

    async def complete(_provider, messages):
        payload = json.loads(messages[-1]["content"])
        observed.append(payload)
        if followup := payload.get("scopedFollowup"):
            assert followup["recentTurns"] == [{"question": followup["question"], "sections": []}]
            return json.dumps({"question": followup["question"]})
        if "evidence" not in payload:
            return json.dumps({"mode": "reply", "content": "已恢复普通对话。"})
        hit = next(hit for hit in payload["evidence"] if hit["text"] == quote)
        return json.dumps(
            {
                "answer": "项目验收以正式签收单为准。",
                "citations": [{"chunkId": hit["chunkId"], "quote": quote}],
            }
        )

    monkeypatch.setattr(OfflineSearchProvider, "public", lambda _self: {"configured": True})
    monkeypatch.setattr(OfflineSearchProvider, "complete", complete, raising=False)
    headers = {"Origin": ORIGIN}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        register(client)

        def upload(name, text, mime="text/html"):
            response = client.post(
                "/api/library/files",
                headers=headers,
                files={"files": (name, text.encode(), mime)},
                data={"document_type": "report"},
            )
            assert response.status_code == 201, response.text
            return response.json()["items"][0]["id"]

        selected = upload("交付说明.html", f"<p>{quote}</p>")
        other = upload("交付说明.html", "<p>另一份交付说明规定以项目群消息为准。</p>")
        pdf = upload("扫描件.pdf", "%PDF-1.4 fixture", "application/pdf")
        assert selected != other
        owner_cookies = dict(client.cookies)
        client.cookies.clear()
        register(client, "scope-reader")
        reader_cookies = dict(client.cookies)
        cid = client.post("/api/legal/conversations", headers=headers, json={}).json()["id"]
        payload = {
            "conversationId": cid,
            "requestId": uuid4().hex,
            "message": f"翻查资料 ID {other}，项目验收以什么为准？",
            "libraryItemId": selected,
        }
        chat = "/api/legal/chat"
        response = client.post(chat, headers=headers, json=payload)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["conversation"]["messages"][0]["libraryItemId"] == selected
        assert result["result"]["sources"][0]["itemId"] == selected
        assert result["result"]["sources"][0]["text"] == quote
        assert len(observed) == 1
        assert {hit["itemId"] for hit in observed[0]["evidence"]} == {selected}

        assert client.post(chat, headers=headers, json=payload).json()["cached"] is True
        assert (
            client.post(chat, headers=headers, json={**payload, "libraryItemId": other}).status_code
            == 409
        )
        unscoped = {key: value for key, value in payload.items() if key != "libraryItemId"}
        assert client.post(chat, headers=headers, json=unscoped).status_code == 409
        assert (
            client.post(
                chat, headers=headers, json={**payload, "attachmentId": "private"}
            ).status_code
            == 400
        )
        assert (
            client.post(
                chat, headers=headers, json={**payload, "libraryItemId": [selected]}
            ).status_code
            == 400
        )
        assert len(observed) == 1

        streamed = client.post(
            chat,
            headers={**headers, "Accept": "text/event-stream"},
            json={**payload, "requestId": uuid4().hex},
        )
        assert streamed.status_code == 200, streamed.text
        done = next(
            event for event in streamed.text.split("\n\n") if event.startswith("event: done\n")
        )
        receipt = json.loads(done.split("\ndata: ", 1)[1])
        assert receipt["assistantMessage"]["sources"][0]["itemId"] == selected
        assert len(observed) == 3
        assert "scopedFollowup" in observed[1]

        unreadable = client.post(
            chat, headers=headers, json={**payload, "requestId": uuid4().hex, "libraryItemId": pdf}
        )
        assert unreadable.status_code == 200, unreadable.text
        assert unreadable.json()["result"]["sources"] == []
        assert unreadable.json()["result"]["evaluation"]["abstained"] is True
        assert "没有可读取的正文" in unreadable.json()["result"]["summary"]["conclusion"]
        assert len(observed) == 3

        ordinary = client.post(
            chat, headers=headers, json={**unscoped, "requestId": uuid4().hex, "message": "你好"}
        )
        assert ordinary.status_code == 200, ordinary.text
        assert "evidence" not in observed[-1]

        client.cookies.clear()
        client.cookies.update(owner_cookies)
        removed = client.delete(f"/api/library/items/{selected}", headers=headers)
        assert removed.status_code == 204, removed.text
        client.cookies.clear()
        client.cookies.update(reader_cookies)
        assert client.post(chat, headers=headers, json=payload).status_code == 404
        assert len(observed) == 4


def test_assistant_conversation_persists_and_clears_its_library_scope(environment):
    app, _settings, _database = environment
    headers = {"Origin": ORIGIN}
    conversations = "/api/legal/conversations"
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        register(client)
        upload = client.post(
            "/api/library/files",
            headers=headers,
            files={"files": ("Scope.html", b"<p>A shared scope</p>", "text/html")},
            data={"document_type": "report"},
        )
        assert upload.status_code == 201, upload.text
        item = upload.json()["items"][0]["id"]
        assert (
            client.post(
                conversations, headers=headers, json={"libraryItemId": "0" * 12}
            ).status_code
            == 404
        )
        created = client.post(conversations, headers=headers, json={"libraryItemId": item})
        assert created.status_code == 200, created.text
        assert created.json()["libraryItemId"] == item
        path = conversations + "/" + created.json()["id"]
        scope_path = path + "/library-scope"

        assert client.get(path).json()["libraryItemId"] == item
        assert client.patch(scope_path, headers=headers, json={}).status_code == 400
        owner_cookies = dict(client.cookies)
        client.cookies.clear()
        assert (
            client.patch(scope_path, headers=headers, json={"libraryItemId": None}).status_code
            == 401
        )
        register(client, "other-user")
        assert (
            client.patch(scope_path, headers=headers, json={"libraryItemId": None}).status_code
            == 404
        )
        client.cookies.clear()
        client.cookies.update(owner_cookies)

        cleared = client.patch(scope_path, headers=headers, json={"libraryItemId": None})
        assert cleared.status_code == 200, cleared.text
        assert_private(cleared)
        assert cleared.json()["libraryItemId"] is None
        assert client.get(path).json()["libraryItemId"] is None
        assert (
            client.patch(scope_path, headers=headers, json={"libraryItemId": "0" * 12}).status_code
            == 404
        )
        assert client.get(path).json()["libraryItemId"] is None
        selected = client.patch(scope_path, headers=headers, json={"libraryItemId": item})
        assert selected.status_code == 200, selected.text
        assert client.get(path).json()["libraryItemId"] == item


def test_assistant_browser_timing_requires_owner_and_logs_once(environment, monkeypatch, caplog):
    app, _settings, _database = environment

    async def complete(_provider, _messages):
        return json.dumps({"mode": "reply", "content": "本地测试回复。"})

    monkeypatch.setattr(OfflineSearchProvider, "public", lambda _self: {"configured": True})
    monkeypatch.setattr(OfflineSearchProvider, "complete", complete, raising=False)
    path = "/api/legal/chat/metrics"
    headers = {"Origin": ORIGIN}
    payload = {"requestId": str(uuid4()), "firstVisibleReplyMs": 21, "totalMs": 54}
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.post(path, headers=headers, json=payload).status_code == 401
        register(client)
        owner_cookie = client.cookies.get(SESSION_COOKIE)
        creation = client.post("/api/legal/conversations", headers=headers, json={})
        assert creation.status_code == 200, creation.text
        conversation_id = creation.json()["id"]
        assert client.post(path, headers=headers, json=payload).status_code == 404
        reply = client.post(
            "/api/legal/chat",
            headers=headers,
            json={
                "conversationId": conversation_id,
                "requestId": payload["requestId"],
                "message": "本地测试问题。",
            },
        )
        assert reply.status_code == 200, reply.text
        client.cookies.clear()
        register(client, "reader")
        assert client.post(path, headers=headers, json=payload).status_code == 404
        client.cookies.clear()
        client.cookies.set(SESSION_COOKIE, owner_cookie)
        for malformed in (
            {"totalMs": 20},
            {"firstVisibleReplyMs": False},
            {"totalMs": 600_001},
            {"requestId": "not-a-browser-request-id"},
            {"content": "不应出现在指标里。"},
        ):
            assert (
                client.post(path, headers=headers, json={**payload, **malformed}).status_code == 400
            )
        with caplog.at_level("INFO", logger=LOGGER_NAME):
            assert client.post(path, headers=headers, json=payload).status_code == 204
            assert (
                client.post(path, headers=headers, json={**payload, "totalMs": 55}).status_code
                == 204
            )

    (timing,) = [
        json.loads(record.getMessage()) for record in caplog.records if record.name == LOGGER_NAME
    ]
    assert timing.pop("timestamp")
    assert timing == {
        "application": "legal-search",
        "event": "reply.rendered",
        "conversationId": conversation_id,
        **payload,
    }


def test_search_conversation_timing_is_correlated_and_metadata_only(environment, caplog):
    app, _settings, _database = environment
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        register(client)
        with caplog.at_level("INFO", logger=LOGGER_NAME):
            response = client.post(
                "/api/legal/conversations",
                json={"private": "fixture-content-must-not-be-logged"},
                headers={"Origin": ORIGIN},
            )
            assert response.status_code == 200
            conversation = response.json()
            saved = client.get(f"/api/legal/conversations/{conversation['id']}")
            assert saved.json() == conversation
    events = [
        json.loads(record.getMessage()) for record in caplog.records if record.name == LOGGER_NAME
    ]
    durations = {
        "firstAuthMs",
        "workspaceMs",
        "reauthMs",
        "dispatchMs",
        "storageQueueMs",
        "storageMs",
        "responseMs",
        "totalMs",
    }
    (timing,) = events
    assert timing["event"] == "conversation.create.finished"
    assert timing["application"] == "legal-search"
    assert timing["conversationId"] == conversation["id"]
    assert timing["statusCode"] == 200
    assert timing["responseEpochMs"] >= timing["arrivedEpochMs"]
    assert set(timing) == durations | {
        "event",
        "application",
        "timestamp",
        "conversationId",
        "statusCode",
        "arrivedEpochMs",
        "responseEpochMs",
    }
    assert all(timing[key] >= 0 for key in durations)
    assert sum(timing[key] for key in durations - {"totalMs"}) == pytest.approx(
        timing["totalMs"], abs=0.01
    )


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
    html, _ = original.save_file("original.html", "text/html", b"<p>Original private document</p>")
    original.create_html_document(html["id"])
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
        ("GET", "/api/legal/chat/requests/private-request"),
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
            "/api/auth/session/renew",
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
        replayed_renew = client.post(
            "/api/auth/session/renew", headers={**valid_cookie, "Origin": ORIGIN}
        )
        assert replayed_renew.status_code == 401
        assert_private(replayed_renew)
        assert "set-cookie" not in replayed_renew.headers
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
        expired_renew = client.post("/api/auth/session/renew", headers={"Origin": ORIGIN})
        assert expired_renew.status_code == 401
        assert "set-cookie" not in expired_renew.headers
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
    html, _ = original.save_file("original.html", "text/html", b"<p>Original private HTML</p>")
    original.create_html_document(html["id"])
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


@pytest.mark.anyio
async def test_private_and_shared_edit_routes_contend_on_the_same_review_lease(environment):
    app, _settings, _database = environment
    transport = httpx.ASGITransport(app=app)
    options = {
        "transport": transport,
        "base_url": "http://127.0.0.1:8000",
        "headers": {"Origin": ORIGIN},
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(**options) as admin,
        httpx.AsyncClient(**options) as owner,
        httpx.AsyncClient(**options) as viewer,
    ):

        async def create_actor(client, username, name):
            response = await client.post(
                "/api/auth/register",
                json={"username": username, "password": PASSWORD, "displayName": name},
            )
            assert response.status_code == 201, response.text
            return response.json()["user"]["id"]

        await create_actor(admin, "lease-admin", "Lease Administrator")
        owner_id = await create_actor(owner, "lease-owner", "Lease Owner")
        viewer_id = await create_actor(viewer, "lease-viewer", "Lease Viewer")
        upload = await owner.post(
            "/api/library/files",
            data={"document_type": "report"},
            files=[
                ("files", ("review.pdf", b"%PDF-1.4 lease fixture", "application/pdf")),
                ("files", ("review.html", b"<p>Original owner document</p>", "text/html")),
            ],
        )
        assert upload.status_code == 201, upload.text
        html_item = next(item for item in upload.json()["items"] if item["fileType"] == "text/html")
        store = app.state.tenants._applications[owner_id].state.documents.store
        shared = f"/api/library/items/{html_item['id']}"
        owner_item = (await owner.get(shared)).json()["item"]
        case_id = owner_item["htmlDocumentId"]
        private = f"/api/html-documents/{case_id}"
        owner_token, admin_token = {"lease_id": "a" * 32}, {"lease_id": "b" * 32}

        assert (await owner.get("/api/auth/me")).json()["user"]["documentPermission"] == "read"
        assert owner_item["canEdit"] is False
        assert (await owner.get(private)).status_code == 200
        assert (await owner.post(private + "/edit-lease", json=owner_token)).status_code == 403
        assert (
            await owner.put(
                private + "/html",
                json={
                    "html": "<p>Read-only owner cannot save</p>",
                    "expected_version": owner_item["htmlVersion"],
                },
            )
        ).status_code == 403
        assert (
            await admin.patch(f"/api/auth/users/{owner_id}", json={"documentPermission": "edit"})
        ).status_code == 200

        start = await owner.post(private + "/edit-lease", json=owner_token)
        assert start.status_code == 200, start.text
        active = start.json()
        assert active == {
            "acquired": True,
            "editor": {"displayName": "Lease Owner"},
            "version": owner_item["htmlVersion"],
        }
        waiting = {**active, "acquired": False}
        assert (await owner.post(private + "/edit-lease", json=admin_token)).json() == waiting
        assert (await admin.post(shared + "/edit-lease", json=admin_token)).json() == waiting
        assert (await admin.post(shared + "/edit-lease", json=owner_token)).json() == waiting
        assert (await viewer.post(shared + "/edit-lease", json=admin_token)).status_code == 403
        assert (
            await viewer.post(shared + "/edit-lease", json={**admin_token, "acquire": False})
        ).json() == waiting
        standalone_pdf = next(
            item for item in upload.json()["items"] if item["fileType"] == "application/pdf"
        )
        observe = {**admin_token, "acquire": False}
        assert (
            await viewer.post(f"/api/library/items/{standalone_pdf['id']}/edit-lease", json=observe)
        ).status_code == 400
        standalone = await owner.post(
            "/api/library/files",
            data={"document_type": "report"},
            files={"files": ("standalone.html", b"<p>Standalone document</p>", "text/html")},
        )
        assert standalone.status_code == 201, standalone.text
        standalone_item = standalone.json()["items"][0]
        assert (
            await viewer.post(
                f"/api/library/items/{standalone_item['id']}/edit-lease", json=observe
            )
        ).json() == {"acquired": False, "editor": None, "version": standalone_item["htmlVersion"]}
        assert (await owner.get("/api/html-documents")).json()["total"] == 2
        assert (
            await admin.post(shared + "/edit-lease/release", json=owner_token)
        ).status_code == 204
        assert (await owner.post(private + "/edit-lease", json=owner_token)).json() == active

        update = {"html": "<p>Owner edit</p>", "expected_version": active["version"]}
        assert (await owner.put(private + "/html", json=update)).status_code == 423
        assert (
            await admin.put(shared + "/html", json={**update, **owner_token})
        ).status_code == 423
        saved = await owner.put(private + "/html", json={**update, **owner_token})
        assert saved.status_code == 200, saved.text
        version = saved.json()["html_version"]
        assert version != active["version"]
        assert (
            await owner.put(private + "/html", json={**update, **owner_token})
        ).status_code == 409
        assert (
            await admin.post(shared + "/edit-lease", json={**admin_token, "acquire": False})
        ).json()["version"] == version

        for _ in range(2):
            assert (
                await owner.post(private + "/edit-lease/release", json=owner_token)
            ).status_code == 204
        admin_lease = await admin.post(shared + "/edit-lease", json=admin_token)
        assert admin_lease.json() == {
            "acquired": True,
            "editor": {"displayName": "Lease Administrator"},
            "version": version,
        }
        admin_saved = await admin.put(
            shared + "/html",
            json={"html": "<p>Administrator edit</p>", "expected_version": version, **admin_token},
        )
        assert admin_saved.status_code == 200, admin_saved.text
        version = admin_saved.json()["item"]["htmlVersion"]
        with store._write_connection() as connection:
            connection.execute(
                "UPDATE html_document_edit_leases "
                "SET expires_at=clock_timestamp() - interval '1 second' WHERE document_id=?",
                (case_id,),
            )
        expired = await viewer.post(shared + "/edit-lease", json={**owner_token, "acquire": False})
        assert expired.json() == {"acquired": False, "editor": None, "version": version}
        update = {"html": "<p>After lease expires</p>", "expected_version": version}
        assert (
            await admin.put(shared + "/html", json={**update, **admin_token})
        ).status_code == 423
        owner_race, admin_race = await asyncio.gather(
            owner.post(private + "/edit-lease", json=owner_token),
            admin.post(shared + "/edit-lease", json=admin_token),
        )
        assert owner_race.status_code == admin_race.status_code == 200
        owner_won = owner_race.json()["acquired"]
        assert admin_race.json()["acquired"] is not owner_won
        holder, holder_path, token = (
            (owner, private, owner_token) if owner_won else (admin, shared, admin_token)
        )
        saved_by_holder = await holder.put(holder_path + "/html", json={**update, **token})
        assert saved_by_holder.status_code == 200
        assert (
            await holder.post(holder_path + "/edit-lease/release", json=token)
        ).status_code == 204

        assert (
            await admin.patch(f"/api/auth/users/{viewer_id}", json={"documentPermission": "edit"})
        ).status_code == 200
        viewer_item = (await viewer.get(shared)).json()["item"]
        assert viewer_item["canEdit"]
        assert not any(
            viewer_item[key] for key in ("canRename", "canDelete", "canOpenPrivateWorkspace")
        )
        assert (await viewer.get(private)).status_code == 404
        assert (await viewer.patch(shared, json={"title": "Forbidden rename"})).status_code == 403
        assert (await viewer.delete(shared)).status_code == 403
        assert (await viewer.post(shared + "/edit-lease", json=admin_token)).json()["acquired"]
        viewer_edit = {
            "html": "<p>Document permission granted</p>",
            "expected_version": viewer_item["htmlVersion"],
            **admin_token,
        }
        assert (await viewer.put(shared + "/html", json=viewer_edit)).status_code == 200
        assert (
            await admin.patch(f"/api/auth/users/{viewer_id}", json={"documentPermission": "read"})
        ).status_code == 200
        assert (await viewer.get(shared)).json()["item"]["canEdit"] is False
        assert (
            await viewer.post(shared + "/edit-lease?renew_only=true", json=admin_token)
        ).status_code == 403
        assert (await viewer.put(shared + "/html", json=viewer_edit)).status_code == 403
        assert (
            await viewer.post(shared + "/edit-lease/release", json=admin_token)
        ).status_code == 204


@asynccontextmanager
async def open_http_stream(app, request):
    """Read ASGI frames without buffering the whole response in HTTPX's test transport."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "scheme": "http",
        "method": request.method,
        "path": request.url.path,
        "raw_path": request.url.raw_path,
        "query_string": request.url.query,
        "headers": [(key.lower(), value) for key, value in request.headers.raw],
        "client": ("127.0.0.1", 30100),
        "server": ("127.0.0.1", 8000),
    }
    disconnect = asyncio.Event()
    messages = asyncio.Queue()
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": request.content, "more_body": False}
        await disconnect.wait()
        return {"type": "http.disconnect"}

    task = asyncio.create_task(app(scope, receive, messages.put))

    async def frame():
        return (await messages.get())["body"].decode()

    try:
        headers = await asyncio.wait_for(messages.get(), 6)
        assert headers["status"] == 200, headers
        assert dict(headers["headers"])[b"content-type"].startswith(b"text/event-stream")
        yield frame
    finally:
        disconnect.set()
        await asyncio.wait_for(task, 6)


@asynccontextmanager
async def open_sse(app, client, path):
    async with open_http_stream(app, client.build_request("GET", path)) as frame:
        assert await asyncio.wait_for(frame(), 6) == 'event: ready\ndata: {"tracksExpiry":true}\n\n'
        yield frame


@pytest.mark.anyio
async def test_risk_stream_ends_when_shared_listener_stops(environment):
    app, _settings, _database = environment
    events = app.state.shared_library.risk_reminders
    async with asyncio.timeout(6):
        async with events.lifespan():
            stream = events.stream(lambda: True)
            assert await anext(stream) == "event: ready\ndata: {}\n\n"
            waiting = asyncio.create_task(anext(stream, None))
            await asyncio.sleep(0)
        assert await waiting is None
        assert not events._subscribers
        assert not events._connected.is_set()


@pytest.mark.anyio
async def test_risk_stream_ends_on_logout_even_when_no_reminders_change(environment, monkeypatch):
    app, _settings, _database = environment
    monkeypatch.setattr(risk_reminders, "_HEARTBEAT_SECONDS", 0.1)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:8000",
            headers={"Origin": ORIGIN},
        ) as admin,
    ):
        account = await admin.post(
            "/api/auth/register", json={"username": "owner", "password": PASSWORD}
        )
        assert account.status_code == 201
        request = admin.build_request("GET", "/api/risks/reminders/stream")
        async with open_http_stream(app, request) as frame:
            async with asyncio.timeout(6):
                assert await frame() == "event: ready\ndata: {}\n\n"
                assert await frame() == ": keep-alive\n\n"
                assert (await admin.post("/api/auth/logout")).status_code == 200
                while remaining := await frame():
                    assert remaining == ": keep-alive\n\n"
        assert not app.state.shared_library.risk_reminders._subscribers


@pytest.mark.anyio
async def test_risk_stream_tracks_only_committed_platform_changes_and_live_sessions(environment):
    app, _settings, database = environment
    options = {
        "transport": httpx.ASGITransport(app=app),
        "base_url": "http://127.0.0.1:8000",
        "headers": {"Origin": ORIGIN},
    }
    path = "/api/risks/reminders/stream"
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(**options) as admin,
        httpx.AsyncClient(**options) as member,
        httpx.AsyncClient(**options) as anonymous,
    ):
        assert (await anonymous.get(path)).status_code == 401
        for client, username in ((admin, "admin"), (member, "member")):
            response = await client.post(
                "/api/auth/register", json={"username": username, "password": PASSWORD}
            )
            assert response.status_code == 201
        user_id = response.json()["user"]["id"]
        account = f"/api/auth/users/{user_id}"
        access = {"documentPermission": "edit"}
        assert (await admin.patch(account, json=access)).status_code == 200
        # Upload under the member's separate schema; the platform owns the stream.
        original = "<p>本协议期限至2020-05-01。</p>".encode()
        upload = await member.post(
            "/api/library/files",
            files={"files": ("expiry.html", original, "text/html")},
            data={"document_type": "contract"},
        )
        assert upload.status_code == 201, upload.text
        async with asyncio.timeout(10):
            while True:
                dashboard = (await admin.get("/api/risks")).json()
                if not dashboard["coverage"].get("pending"):
                    break
                await asyncio.sleep(0.05)
        (item,) = dashboard["items"]
        endpoint = f"/api/risks/items/{item['itemId']}/evidence/{item['evidenceId']}"
        assign = {"version": item["version"], "assigneeId": user_id, "expectedAssigneeId": None}

        async with (
            open_http_stream(app, admin.build_request("GET", path)) as admin_frame,
            open_http_stream(app, member.build_request("GET", path)) as member_frame,
        ):

            async def expect_both(frame):
                for consumer in (admin_frame, member_frame):
                    assert await asyncio.wait_for(consumer(), 5) == frame

            await expect_both("event: ready\ndata: {}\n\n")
            # NOTIFY from another platform, rolled-back and rejected changes are silent.
            with closing(database.connect("auth")) as db:
                publish_reminder_change(db, database.schema_prefix + "_other", "access")
                db.commit()
                publish_reminder_change(db, database.schema_prefix, "assignment")
                db.rollback()
            assert (await admin.patch(account, json=access)).status_code == 200
            invalid = {**assign, "version": "replaced"}
            assert (await admin.post(endpoint + "/assign", json=invalid)).status_code == 409
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(member_frame(), 0.2)
            assignment = "event: change\ndata: assignment\n\n"
            assert (await admin.post(endpoint + "/assign", json=assign)).status_code == 204
            await expect_both(assignment)
            assert (await member.get("/api/risks/reminders")).json()["count"] == 1
            (assigned,) = (await member.get("/api/risks")).json()["items"]
            cancel = {
                "version": item["version"],
                "expectedAssigneeId": user_id,
                "expectedAssignedAt": assigned["assignedAt"],
            }
            assert (await admin.post(endpoint + "/assign", json=assign)).status_code == 204
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(member_frame(), 0.2)
            assert (await admin.post(endpoint + "/unassign", json=cancel)).status_code == 204
            await expect_both(assignment)
            assert (await member.get("/api/risks/reminders")).json()["count"] == 0
            assert (await admin.post(endpoint + "/assign", json=assign)).status_code == 204
            await expect_both(assignment)
            (reassigned,) = (await member.get("/api/risks")).json()["items"]
            outcome = {
                "version": item["version"],
                "expectedAssigneeId": user_id,
                "expectedAssignedAt": reassigned["assignedAt"],
                "status": "renewed",
            }
            assert (await member.post(endpoint + "/resolve", json=outcome)).status_code == 204
            await expect_both("event: change\ndata: resolution\n\n")
            assert (
                await admin.patch(account, json={"documentPermission": "read"})
            ).status_code == 200
            await expect_both("event: change\ndata: access\n\n")
            assert (await admin.patch(account, json={"active": False})).status_code == 200
            assert await asyncio.wait_for(admin_frame(), 5) == "event: change\ndata: access\n\n"
            assert await asyncio.wait_for(member_frame(), 5) == ""
            assert (await member.get(path)).status_code == 401
        assert not app.state.shared_library.risk_reminders._subscribers


@pytest.mark.anyio
async def test_edit_lease_events_are_scoped_to_committed_changes_and_expiry(
    environment, monkeypatch
):
    app, _settings, _database = environment
    options = {
        "transport": httpx.ASGITransport(app=app),
        "base_url": "http://127.0.0.1:8000",
        "headers": {"Origin": ORIGIN},
    }
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(**options) as owner,
        httpx.AsyncClient(**options) as viewer,
        httpx.AsyncClient(**options) as anonymous,
    ):
        for client, username in ((owner, "events-owner"), (viewer, "events-viewer")):
            response = await client.post(
                "/api/auth/register", json={"username": username, "password": PASSWORD}
            )
            assert response.status_code == 201, response.text

        async def make_case(filename):
            upload = await owner.post(
                "/api/library/files",
                data={"document_type": "report"},
                files={"files": (filename, f"<p>{filename}</p>".encode(), "text/html")},
            )
            assert upload.status_code == 201, upload.text
            item = upload.json()["items"][0]
            detail = (await owner.get(f"/api/library/items/{item['id']}")).json()["item"]
            return (
                item["id"],
                f"/api/html-documents/{detail['htmlDocumentId']}",
                detail["htmlVersion"],
            )

        original, private, version = await make_case("events.html")
        _, other_case, _ = await make_case("isolated.html")
        changed = await owner.put(
            private + "/html", json={"html": "<p>Updated source</p>", "expected_version": version}
        )
        assert changed.status_code == 200, changed.text
        shared_lease = f"/api/library/items/{original}/edit-lease"
        private_lease = private + "/edit-lease"
        assert (
            await asyncio.wait_for(anonymous.get(shared_lease + "/events"), 5)
        ).status_code == 401
        assert (await asyncio.wait_for(viewer.get(private_lease + "/events"), 5)).status_code == 404

        token = {"lease_id": "c" * 32}
        change = "event: change\ndata: {}\n\n"
        async with (
            open_sse(app, owner, private_lease + "/events") as owner_frame,
            open_sse(app, viewer, shared_lease + "/events") as alias_frame,
            open_sse(app, owner, other_case + "/edit-lease/events") as unrelated_frame,
        ):
            acquired = await owner.post(private_lease, json=token)
            assert acquired.json()["acquired"] is True
            assert await asyncio.wait_for(owner_frame(), 4) == change
            assert await asyncio.wait_for(alias_frame(), 4) == change

            renewed = await owner.post(private_lease + "?renew_only=true", json=token)
            assert renewed.json() == acquired.json()
            assert (await viewer.post(shared_lease + "/release", json=token)).status_code == 204
            for frame in (owner_frame, alias_frame, unrelated_frame):
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(frame(), 0.2)

            assert (await owner.post(private_lease + "/release", json=token)).status_code == 204
            assert await asyncio.wait_for(owner_frame(), 4) == change
            assert await asyncio.wait_for(alias_frame(), 4) == change
            late_heartbeat = await owner.post(private_lease + "?renew_only=true", json=token)
            assert late_heartbeat.json() == {
                "acquired": False,
                "editor": None,
                "version": changed.json()["html_version"],
            }
            for frame in (owner_frame, alias_frame, unrelated_frame):
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(frame(), 0.2)
        assert app.state.tenants.edit_lease_events._subscriptions == {}

        # Let the watcher reach its original deadline after the renewal commits.
        expiry_reads = asyncio.Queue()
        renewal_committed = asyncio.Event()
        run_blocking = edit_events.run_blocking

        async def observe_expiry(read_remaining):
            remaining = await run_blocking(read_remaining)
            expiry_reads.put_nowait(remaining)
            if remaining is not None and not renewal_committed.is_set():
                await renewal_committed.wait()
                return 0
            return remaining

        monkeypatch.setattr(edit_events, "run_blocking", observe_expiry)
        async with open_sse(app, viewer, shared_lease + "/events") as frame:
            try:
                assert await asyncio.wait_for(expiry_reads.get(), 4) is None
                assert (await owner.post(private_lease, json=token)).json()["acquired"]
                assert await asyncio.wait_for(frame(), 4) == change
                assert await asyncio.wait_for(expiry_reads.get(), 4) > 0

                monkeypatch.setattr("lunar_api.repositories.documents.store.EDIT_LEASE_SECONDS", 4)
                assert (await owner.post(private_lease + "?renew_only=true", json=token)).json()[
                    "acquired"
                ]
            finally:
                renewal_committed.set()
            renewed_remaining = await asyncio.wait_for(expiry_reads.get(), 4)
            assert 0 < renewed_remaining <= 4
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(frame(), 0.2)
            assert await asyncio.wait_for(frame(), 6) == change
            async with asyncio.timeout(3):
                while await expiry_reads.get() is not None:
                    pass

        standalone = await owner.post(
            "/api/library/files",
            data={"document_type": "report"},
            files={"files": ("just-uploaded.html", b"<p>Just uploaded</p>", "text/html")},
        )
        assert standalone.status_code == 201, standalone.text
        standalone_id = standalone.json()["items"][0]["id"]
        async with open_sse(app, viewer, f"/api/library/items/{standalone_id}/edit-lease/events"):
            assert await asyncio.wait_for(expiry_reads.get(), 4) is None
        assert app.state.tenants.edit_lease_events._subscriptions == {}


@pytest.mark.anyio
async def test_edit_lease_hold_renews_only_while_connected_and_authenticated(
    environment, monkeypatch
):
    app, _settings, _database = environment
    options = {
        "transport": httpx.ASGITransport(app=app),
        "base_url": "http://127.0.0.1:8000",
        "headers": {"Origin": ORIGIN},
    }
    module = "lunar_api.storage.documents.edit_events"
    pulse_seconds = 0.25
    monkeypatch.setattr(f"{module}._HOLD_PULSE_SECONDS", pulse_seconds)

    async def event(frame):
        name, data = (await asyncio.wait_for(frame(), 4)).strip().splitlines()
        return name.removeprefix("event: "), json.loads(data.removeprefix("data: "))

    async def ending(frame, name):
        async with asyncio.timeout(4):
            while (actual := await event(frame))[0] == "renewed":
                pass
        assert actual == (name, {})
        assert await asyncio.wait_for(frame(), 4) == ""

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(**options) as administrator,
        httpx.AsyncClient(**options) as owner,
        httpx.AsyncClient(**options) as anonymous,
    ):
        identities = []
        for client, username in ((administrator, "hold-admin"), (owner, "hold-owner")):
            response = await client.post(
                "/api/auth/register", json={"username": username, "password": PASSWORD}
            )
            assert response.status_code == 201, response.text
            identities.append(response.json()["user"]["id"])
        owner_account = f"/api/auth/users/{identities[1]}"
        assert (
            await administrator.patch(owner_account, json={"documentPermission": "edit"})
        ).status_code == 200

        upload = await owner.post(
            "/api/library/files",
            data={"document_type": "report"},
            files={"files": ("hold.html", b"<p>Hold fixture</p>", "text/html")},
        )
        assert upload.status_code == 201, upload.text
        item_id = upload.json()["items"][0]["id"]
        item_path = f"/api/library/items/{item_id}"
        case_id = (await owner.get(item_path)).json()["item"]["htmlDocumentId"]
        private = f"/api/html-documents/{case_id}/edit-lease"
        shared = item_path + "/edit-lease"
        own_token, other_token = {"lease_id": "a" * 32}, {"lease_id": "b" * 32}
        owner_store = app.state.tenants._applications[identities[1]].state.documents.store

        def expiry():
            with closing(owner_store._connect()) as connection:
                row = connection.execute(
                    "SELECT expires_at FROM html_document_edit_leases WHERE document_id=?",
                    (case_id,),
                ).fetchone()
                return row[0] if row is not None else None

        def hold(client, path, token):
            return open_http_stream(app, client.build_request("POST", path + "/hold", json=token))

        assert (await anonymous.post(shared + "/hold", json=own_token)).status_code == 401
        assert (await owner.post(private + "/hold", json={"lease_id": "bad"})).status_code == 422
        async with hold(owner, private, own_token) as frame:
            await ending(frame, "lost")
        assert expiry() is None
        assert (await owner.post(private, json=own_token)).json()["acquired"] is True
        async with hold(owner, private, other_token) as frame:
            await ending(frame, "lost")
        async with hold(administrator, shared, own_token) as frame:
            await ending(frame, "lost")

        async with hold(owner, private, own_token) as frame:
            assert await event(frame) == ("renewed", {"elapsed_ms": 0})
            initial_expiry = expiry()
            name, data = await event(frame)
            # asyncio can wake one clock tick early. The stream truncates to whole ms.
            clock_tick = time.get_clock_info("monotonic").resolution
            assert name == "renewed"
            assert data["elapsed_ms"] >= int((pulse_seconds - clock_tick) * 1000)
            assert expiry() > initial_expiry
            assert (await administrator.post(shared, json=other_token)).json()["acquired"] is False
        disconnected_expiry = expiry()
        await asyncio.sleep(0.55)
        assert expiry() == disconnected_expiry

        async with hold(owner, private, own_token) as frame:
            assert await event(frame) == ("renewed", {"elapsed_ms": 0})
            assert (
                await administrator.patch(owner_account, json={"documentPermission": "read"})
            ).status_code == 200
            await ending(frame, "lost")
        assert (await owner.post(private, json=own_token)).status_code == 403
        assert (await owner.post(private + "/release", json=own_token)).status_code == 204
        assert expiry() is None

        assert (await administrator.post(shared, json=other_token)).json()["acquired"] is True
        observer_limit = 0.65
        monkeypatch.setattr(f"{module}._STREAM_SECONDS", observer_limit)
        async with hold(administrator, shared, other_token) as frame:
            assert await event(frame) == ("renewed", {"elapsed_ms": 0})
            # Observers still reconnect at their bounded limit. The same holder
            # connection renews beyond it and continues to enforce authentication.
            async with asyncio.timeout(4):
                while True:
                    name, data = await event(frame)
                    assert name == "renewed"
                    if data["elapsed_ms"] >= observer_limit * 1000:
                        break
            assert (await owner.post(private, json=own_token)).status_code == 403
            assert (await administrator.post("/api/auth/logout")).status_code == 200
            await ending(frame, "lost")
