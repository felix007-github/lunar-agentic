"""Production application composition on isolated PostgreSQL schemas."""

import asyncio
import os
from contextlib import closing
from uuid import uuid4

import httpx
import pytest
from starlette.routing import Mount

from lunar_api import app as application
from lunar_api.config import Settings
from lunar_api.storage.database import PostgresDatabase
from tests.citations.test_api import SOURCE, Model
from tests.database import TestClient
from tests.documents.test_review_cases import _upload_pair

ORIGIN = {"Origin": "http://127.0.0.1:5100"}


@pytest.fixture
def postgres_environment():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    import psycopg
    from psycopg import sql

    prefix = "test_platform_" + uuid4().hex[:16]
    try:
        yield url, prefix
    finally:
        with psycopg.connect(url, autocommit=True) as connection:
            schemas = connection.execute(
                "SELECT nspname FROM pg_namespace WHERE left(nspname, %s) = %s",
                (len(prefix) + 1, prefix + "_"),
            ).fetchall()
            for (name,) in schemas:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


@pytest.fixture(autouse=True)
def forbid_remote_model_requests(monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError("Platform persistence tests must not make external HTTP requests")

    monkeypatch.setattr(httpx.AsyncClient, "request", forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "post", forbidden)


class UnusedTools:
    url = "http://tools.invalid"

    async def manifest(self):
        raise AssertionError("History and citation operations must not request remote tools")


def settings(directory, environment):
    url, prefix = environment
    return Settings(
        data_dir=directory,
        environ={},
        env_file=None,
        database_url=url,
        database_schema_prefix=prefix,
    )


def create_app(configuration, **overrides):
    return application.create_user_app(
        configuration, overrides={"tools_client": UnusedTools(), **overrides}
    )


def client_for(app):
    return TestClient(
        app,
        base_url="http://127.0.0.1:8000",
        headers=ORIGIN,
        backend_options={"loop_factory": asyncio.SelectorEventLoop},
    )


def assert_no_sqlite(directory):
    assert list(directory.rglob("*.sqlite3")) == []
    assert list(directory.rglob("*.db")) == []


def test_root_postgres_routes_documents_and_chat_survive_restart(postgres_environment, tmp_path):
    from psycopg_pool import PoolClosed

    configuration = settings(tmp_path, postgres_environment)
    app = create_app(configuration)
    assert not any(isinstance(route, Mount) for route in app.routes)
    with client_for(app) as client:
        health = client.get("/health").json()
        assert health["service"] == "lunar-api"
        assert health["status"] == "ok"
        assert health["modules"] == ["documents", "studio", "search", "citations"]
        paths = client.get("/openapi.json").json()["paths"]
        assert {
            "/api/files",
            "/api/review-cases",
            "/api/ai-editor/chat",
            "/api/legal/chat",
            "/api/legal/conversations",
            "/api/citations/documents",
        } <= paths.keys()
        assert app.state.database is app.state.documents.store.database
        assert app.state.database is app.state.search.repository.database
        assert app.state.studio.chat.store.store is app.state.documents.store
        pdf_id, html_id = _upload_pair(client)
        created = client.post(
            "/api/review-cases", json={"pdf_file_id": pdf_id, "html_file_id": html_id}
        )
        assert created.status_code == 201
        case_id = created.json()["review_case_id"]
        messages = f"/api/review-cases/{case_id}/chat-messages"
        saved = client.put(
            f"{messages}/message-1",
            json={
                "role": "assistant",
                "content": "持久化的文档会话",
                "status": "complete",
                "metadata_json": {"fixture": "postgres-platform"},
            },
        )
        assert saved.status_code == 200
        saved = saved.json()
        assert client.get(f"/api/ai-editor/documents/{case_id}/messages").json()["items"] == [saved]
    with pytest.raises(PoolClosed):
        app.state.database.connect("documents")

    restarted = create_app(settings(tmp_path, postgres_environment))
    with client_for(restarted) as client:
        assert client.get(messages).json()["items"] == [saved]
        assert client.get(f"/api/files/{pdf_id}/download").content.startswith(b"%PDF-")
        replacement = "<html><body>PostgreSQL保存后的文档</body></html>"
        update = client.put(f"/api/review-cases/{case_id}/html", json={"html": replacement})
        assert update.status_code == 200
        assert (
            client.get(f"/api/files/{update.json()['html_file_id']}/download").text == replacement
        )
    with pytest.raises(PoolClosed):
        restarted.state.database.connect("documents")
    assert_no_sqlite(tmp_path)


def test_root_postgres_search_and_citations_keep_cross_schema_history(
    postgres_environment, tmp_path
):
    model = Model()
    app = create_app(settings(tmp_path, postgres_environment), citation_provider=model)
    with client_for(app) as client:
        response = client.post("/api/legal/conversations", json={})
        assert response.status_code == 200
        chat_id = response.json()["id"]
        renamed = client.patch(
            f"/api/legal/conversations/{chat_id}", json={"title": "  PostgreSQL 引用会话  "}
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "PostgreSQL 引用会话"
        uploaded = client.post(
            "/api/citations/documents",
            files={"file": ("citation-fixture.html", SOURCE.encode(), "text/html")},
            data={"conversationId": chat_id, "instruction": "识别引用"},
        )
        assert uploaded.status_code == 201, uploaded.text
        document = uploaded.json()
        document_url = f"/api/citations/documents/{document['id']}"
        result = client.post(document_url + "/analyze", json={"revision": document["revision"]})
        assert result.status_code == 200, result.text
        assert result.json()["counts"]["accepted"] == 2
        history = client.get(f"/api/legal/conversations/{chat_id}").json()
        assert [message["kind"] for message in history["messages"]] == [
            "citation_upload",
            "citation_task",
        ]
        assert all(
            message["citationDocumentId"] == document["id"] for message in history["messages"]
        )
        assert "已生成 2 处引用标注" in history["messages"][1]["content"]
        exported = client.get(document_url + "/export").text
        assert 'data-type="citation"' in exported
        assert len(model.calls) == 1

    restarted = create_app(settings(tmp_path, postgres_environment), citation_provider=model)
    with client_for(restarted) as client:
        restored = client.get(f"/api/legal/conversations/{chat_id}")
        assert restored.status_code == 200
        assert restored.json()["title"] == "PostgreSQL 引用会话"
        assert restored.json()["messages"] == history["messages"]
        assert client.get(document_url + "/export").text == exported
        deleted = client.delete(f"/api/legal/conversations/{chat_id}")
        assert deleted.status_code == 200
        assert client.get(f"/api/legal/conversations/{chat_id}").status_code == 404
        retained = client.get(document_url)
        assert retained.status_code == 200
        assert retained.json()["conversationId"] is None
        linked = client.post(document_url + "/conversation", json={})
        assert linked.status_code == 200
        assert linked.json()["id"] != chat_id
        assert linked.json()["messages"][0]["citationDocumentId"] == document["id"]
        assert len(model.calls) == 1
    assert_no_sqlite(tmp_path)


def test_root_application_does_not_close_a_borrowed_postgres_pool(postgres_environment, tmp_path):
    url, prefix = postgres_environment
    database = PostgresDatabase(url, prefix)
    try:
        app = create_app(settings(tmp_path, postgres_environment), database=database)
        with client_for(app) as client:
            assert client.get("/health").status_code == 200
        with closing(database.existing_connection("documents")) as connection:
            assert connection.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
    finally:
        database.close()
    assert_no_sqlite(tmp_path)


@pytest.mark.parametrize("borrowed", [False, True])
def test_root_application_closes_only_owned_pool_when_factory_assembly_fails(
    tmp_path, monkeypatch, borrowed
):
    class Database:
        closed = False

        def bind_file_root(self, directory):
            pass

        def close(self):
            self.closed = True

    database = Database()
    monkeypatch.setattr(application, "PostgresDatabase", lambda *args: database)

    def failing_repository(*args, **kwargs):
        raise RuntimeError("isolated factory assembly failure")

    monkeypatch.setattr(application, "CitationRepository", failing_repository)
    overrides = {"database": database} if borrowed else {}
    with pytest.raises(RuntimeError, match="isolated factory assembly failure"):
        create_app(settings(tmp_path, ("postgresql://unused/fixture", "test_factory")), **overrides)
    assert database.closed is (not borrowed)


def test_migrated_postgres_file_root_mismatch_rejects_startup_and_closes_pool(
    postgres_environment, tmp_path, monkeypatch
):
    import psycopg
    from psycopg import sql
    from psycopg_pool import PoolClosed

    url, prefix = postgres_environment
    metadata_schema = prefix + "_metadata"
    table = sql.Identifier(metadata_schema, "storage_roots")
    with psycopg.connect(url) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(metadata_schema)))
        connection.execute(
            sql.SQL("CREATE TABLE {} (module TEXT PRIMARY KEY, path TEXT)").format(table)
        )
        connection.execute(
            sql.SQL("INSERT INTO {} VALUES (%s, %s)").format(table),
            ("documents", str((tmp_path / "original-documents").resolve())),
        )
    created = []

    def database_factory(*args, **kwargs):
        database = PostgresDatabase(*args, **kwargs)
        created.append(database)
        return database

    monkeypatch.setattr(application, "PostgresDatabase", database_factory)
    with pytest.raises(ValueError, match="document directory"):
        create_app(settings(tmp_path / "different-root", postgres_environment))
    assert len(created) == 1
    with pytest.raises(PoolClosed):
        created[0].connect("metadata")
    assert not (tmp_path / "different-root").exists()
