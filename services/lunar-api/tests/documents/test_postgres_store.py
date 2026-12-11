"""Documents contracts against a real, explicitly configured PostgreSQL server."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from contextlib import closing
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from lunar_api.common.studio.errors import ServiceError
from lunar_api.repositories.documents.store import FileNotFoundInStore
from lunar_api.repositories.studio.chat import LocalChatStore
from lunar_api.storage.database import PostgresDatabase, table_columns
from tests.database import Store, TestClient
from tests.document_cleanup_command import document_cleanup as cleanup_files
from tests.factories import documents_app as create_app

from .test_review_cases import _upload_pair


@pytest.fixture
def postgres_database():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    import psycopg
    from psycopg import sql

    prefix = "test_documents_" + uuid4().hex[:16]
    database = PostgresDatabase(url, schema_prefix=prefix)
    try:
        yield database
    finally:
        database.close()
        # Only this fixture's random namespace is disposable. Avoid asking a
        # repository connection to re-create the schema while cleaning up.
        with psycopg.connect(url, autocommit=True) as connection:
            schemas = connection.execute(
                "SELECT nspname FROM pg_namespace WHERE left(nspname, %s) = %s",
                (len(prefix) + 1, prefix + "_"),
            ).fetchall()
            for (name,) in schemas:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def test_postgres_documents_and_chat_survive_restart(postgres_database, tmp_path):
    with TestClient(create_app(str(tmp_path), database=postgres_database)) as client:
        pdf_id, html_id = _upload_pair(client)
        created = client.post(
            "/api/review-cases", json={"pdf_file_id": pdf_id, "html_file_id": html_id}
        )
        assert created.status_code == 201
        case_id = created.json()["review_case_id"]
        messages = f"/api/review-cases/{case_id}/chat-messages"
        assert (
            client.put(
                f"{messages}/user-1",
                json={"role": "user", "content": "概括本文", "status": "complete"},
            ).status_code
            == 200
        )
        reply = {
            "role": "assistant",
            "content": "这是回复",
            "status": "pending",
            "metadata_json": {"proposalId": "proposal-1", "replyTo": "user-1"},
        }
        initial = client.put(f"{messages}/assistant-1", json=reply).json()
        accepted = client.put(
            f"{messages}/assistant-1", json={**reply, "status": "accepted"}
        ).json()
        assert accepted["sequence"] == initial["sequence"]
        assert accepted["created_at"] == initial["created_at"]
        page = client.get(messages, params={"limit": 1}).json()
        assert page["has_more"] is True
        assert page["items"] == [accepted]
        previous = client.get(messages, params={"before": accepted["sequence"], "limit": 1}).json()
        assert previous["has_more"] is False
        assert previous["items"][0]["id"] == "user-1"

    with TestClient(create_app(str(tmp_path), database=postgres_database)) as restarted:
        saved = restarted.get(messages).json()["items"]
        assert [message["id"] for message in saved] == ["user-1", "assistant-1"]
        assert saved[1] == accepted
        updated_html = "<html><body><p>保存后的内容</p></body></html>"
        update = restarted.put(
            f"/api/review-cases/{case_id}/html",
            json={
                "html": updated_html,
                "expected_version": created.json()["html_version"],
            },
        )
        assert update.status_code == 200
        download = restarted.get(f"/api/files/{update.json()['html_file_id']}/download")
        assert download.status_code == 200
        assert download.text == updated_html
        assert restarted.get("/api/review-cases").json()["total"] == 1
    assert not (tmp_path / "lunar-agent.db").exists()


def test_postgres_delete_cascades_chat_but_preserves_shared_files(postgres_database, tmp_path):
    with TestClient(create_app(str(tmp_path), database=postgres_database)) as client:
        pdf_id, html_id = _upload_pair(client)
        cases = [
            client.post(
                "/api/review-cases", json={"pdf_file_id": pdf_id, "html_file_id": html_id}
            ).json()["review_case_id"]
            for _ in range(2)
        ]
        for case_id in cases:
            assert (
                client.put(
                    f"/api/review-cases/{case_id}/chat-messages/shared-id",
                    json={"role": "assistant", "content": case_id, "status": "complete"},
                ).status_code
                == 200
            )
        assert client.delete(f"/api/review-cases/{cases[0]}").status_code == 204
        assert client.get(f"/api/files/{pdf_id}/download").status_code == 200
        remaining = client.get(f"/api/review-cases/{cases[1]}/chat-messages").json()["items"]
        assert len(remaining) == 1
        assert remaining[0]["content"] == cases[1]
        with closing(postgres_database.connect("documents")) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM chat_messages WHERE review_case_id = ?", (cases[0],)
            ).fetchone()[0]
        assert count == 0
        assert client.delete(f"/api/review-cases/{cases[1]}").status_code == 204
        assert client.get(f"/api/files/{pdf_id}/download").status_code == 404
        assert not (tmp_path / "files" / pdf_id).exists()


def test_postgres_rolls_back_metadata_and_leaves_legacy_database_untouched(
    postgres_database, tmp_path
):
    legacy = tmp_path / "redline.db"
    legacy.write_bytes(b"legacy source remains untouched")
    store = Store(tmp_path, database=postgres_database)
    data = b"%PDF-1.4 rolled-back fixture"
    file_id = hashlib.sha256(data).hexdigest()
    with pytest.raises(RuntimeError, match="rollback fixture"):
        with store._write_connection() as connection:
            store._save_file(connection, "rollback.pdf", "application/pdf", data)
            raise RuntimeError("rollback fixture")
    with pytest.raises(FileNotFoundInStore):
        store.get_file(file_id)
    assert legacy.read_bytes() == b"legacy source remains untouched"
    assert not (tmp_path / "lunar-agent.db").exists()


def test_postgres_chat_errors_do_not_expose_connection_details():
    psycopg = pytest.importorskip("psycopg")

    class UnavailableStore:
        def list_chat_messages(self, document, limit, before):
            raise psycopg.OperationalError("private PostgreSQL connection details")

    async def scenario():
        with pytest.raises(ServiceError) as failure:
            await LocalChatStore(UnavailableStore()).list("document")
        assert failure.value.status == 503
        assert failure.value.code == "chat-storage-unavailable"
        assert "private" not in failure.value.message

    asyncio.run(scenario())


def _cleanup_settings(database, directory):
    return SimpleNamespace(
        database_url=database.dsn,
        database_schema_prefix=database.schema_prefix,
        paths={"documents": directory},
    )


def test_postgres_cleanup_previews_then_applies_using_active_metadata(
    postgres_database, tmp_path, monkeypatch, capsys
):
    store = Store(tmp_path, database=postgres_database)
    file, _ = store.save_file("old.html", "text/html", b"<p>expired orphan</p>")
    expired = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    with store._write_connection() as connection:
        connection.execute(
            "UPDATE files SET created_at = ?, pending_upload_at = NULL WHERE id = ?",
            (expired, file["id"]),
        )
    monkeypatch.setattr(
        cleanup_files.config,
        "Settings",
        lambda: _cleanup_settings(postgres_database, tmp_path),
    )
    assert cleanup_files.main(["--data-dir", str(tmp_path)]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview["database"] == "postgresql"
    assert preview["dry_run"] is True
    assert preview["candidate_count"] == 1
    assert store.file_path(file["id"]).exists()
    assert cleanup_files.main(["--apply"]) == 0
    applied = json.loads(capsys.readouterr().out)
    assert applied["removed_contents"] == 1
    with pytest.raises(FileNotFoundInStore):
        store.get_file(file["id"])
    assert not (store.files_dir / file["id"]).exists()


def test_postgres_cleanup_refuses_missing_schema_without_creating_it(
    postgres_database, tmp_path, monkeypatch
):
    import psycopg

    monkeypatch.setattr(
        cleanup_files.config,
        "Settings",
        lambda: _cleanup_settings(postgres_database, tmp_path),
    )
    with pytest.raises(SystemExit) as error:
        cleanup_files.main(["--apply"])
    assert error.value.code == 2
    with psycopg.connect(postgres_database.dsn) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM pg_namespace WHERE nspname = %s",
            (postgres_database.schema_name("documents"),),
        ).fetchone()[0]
    assert count == 0
    assert not (tmp_path / "files").exists()


def test_read_only_store_does_not_create_files_directory(tmp_path, postgres_database):
    from lunar_api.repositories.documents.store import Store as DocumentStore

    store = DocumentStore(tmp_path, database=postgres_database, initialize=False)
    assert store.files_dir == tmp_path / "files"
    assert not (tmp_path / "files").exists()


def test_documents_migrations_record_versions_once(postgres_database):
    import lunar_api.services.library.service  # noqa: F401  (registers the documents migrations)
    from lunar_api.storage.migrations import apply_migrations

    apply_migrations(postgres_database, "documents")
    with closing(postgres_database.connect("documents")) as db:
        versions = [row[0] for row in db.execute("SELECT version FROM schema_migrations")]
        columns = table_columns(db, "files")
    assert {1, 2, 3, 4, 5, 9} <= set(versions)
    assert "file_type" in columns
    assert "content_type" not in columns
    assert len(versions) == len(set(versions))
    apply_migrations(postgres_database, "documents")
    with closing(postgres_database.connect("documents")) as db:
        assert [row[0] for row in db.execute("SELECT version FROM schema_migrations")] == versions


def test_documents_file_type_migration_preserves_a_legacy_upload(postgres_database, tmp_path):
    store = Store(tmp_path, database=postgres_database)
    body = b"<p>HTML uploaded before the migration</p>"
    file, _ = store.save_file("old.html", "text/html", body, retain=True)
    with closing(postgres_database.connect("documents")) as db, db:
        db.execute("ALTER TABLE files RENAME COLUMN file_type TO content_type")
        db.execute("DELETE FROM schema_migrations WHERE version = 9")

    restarted_database = PostgresDatabase(postgres_database.dsn, postgres_database.schema_prefix)
    try:
        restarted = Store(tmp_path, database=restarted_database)
        assert restarted.get_library_file(file["id"])["file_type"] == "text/html"
        assert restarted.file_path(file["id"]).read_bytes() == body
        with closing(restarted_database.connect("documents")) as db:
            assert "content_type" not in table_columns(db, "files")
            assert db.execute("SELECT version FROM schema_migrations WHERE version = 9").fetchone()
    finally:
        restarted_database.close()
