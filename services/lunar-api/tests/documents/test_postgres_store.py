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
from lunar_api.repositories.library.ids import LibraryIdStore
from lunar_api.repositories.studio.chat import LocalChatStore
from lunar_api.repositories.studio.runs import RunStore
from lunar_api.services.auth.service import AuthService
from lunar_api.storage.database import PostgresDatabase, table_columns
from tests.database import Store, TestClient
from tests.document_cleanup_command import document_cleanup as cleanup_files
from tests.factories import documents_app as create_app

from .test_review_cases import _upload_documents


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
        _, html_id = _upload_documents(client)
        created = client.post("/api/review-cases", json={"html_file_id": html_id})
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
        pdf_id, html_id = _upload_documents(client)
        cases = [
            client.post("/api/review-cases", json={"html_file_id": html_id}).json()[
                "review_case_id"
            ]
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
        runs = RunStore(postgres_database)
        first_run, second_run = [
            runs.begin_turn(document, "stored-turn", "Private instruction") for document in cases
        ]
        with runs.transaction() as db:
            db.execute(
                "INSERT INTO run_requests VALUES (?, ?, ?, ?, ?, NULL, ?, ?, NULL)",
                ("first-request", first_run, "digest", "private prompt", "edit", "completed", "{}"),
            )
        assert client.delete(f"/api/html-documents/{cases[0]}").status_code == 204
        with pytest.raises(ServiceError) as deleted:
            runs.get(first_run)
        assert deleted.value.status == 404
        with pytest.raises(ServiceError) as deleted:
            runs.begin_turn(cases[0], "stale-turn", "Do not recreate deleted chat")
        assert deleted.value.status == 404
        assert runs.get(second_run)["id"] == second_run
        with runs.transaction() as db:
            assert (
                db.execute("SELECT 1 FROM run_requests WHERE run_id=?", (first_run,)).fetchone()
                is None
            )
        assert client.get(f"/api/files/{html_id}/download").status_code == 200
        remaining = client.get(f"/api/review-cases/{cases[1]}/chat-messages").json()["items"]
        assert len(remaining) == 1
        assert remaining[0]["content"] == cases[1]
        with closing(postgres_database.connect("documents")) as connection:
            count = connection.execute(
                "SELECT COUNT(*) FROM chat_messages WHERE document_id = ?", (cases[0],)
            ).fetchone()[0]
        assert count == 0
        assert client.delete(f"/api/review-cases/{cases[1]}").status_code == 204
        assert client.get(f"/api/files/{html_id}/download").status_code == 404
        assert not (tmp_path / "files" / html_id).exists()
        assert client.get(f"/api/files/{pdf_id}/download").status_code == 200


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
    assert {1, 2, 3, 4, 5, 9, 10, 11} <= set(versions)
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


def test_html_filename_migration_prefers_retained_original_and_keeps_identity(
    postgres_database, tmp_path
):
    store = Store(tmp_path, database=postgres_database)
    original, _ = store.save_file("original.htm", "text/html", b"<p>Earlier body</p>")
    shared = store.save_html_document("shared.html", b"<p>Current body</p>")
    first = store.create_html_document(shared["html_file_id"])
    store.rename_html_document(first["id"], "Edited title")
    with store._write_connection() as db:
        db.execute(
            "UPDATE html_documents SET original_html_file_id=? WHERE id=?",
            (original["id"], first["id"]),
        )
        db.execute("ALTER TABLE html_documents DROP COLUMN html_filename")
        db.execute("DELETE FROM schema_migrations WHERE version=19")

    with closing(PostgresDatabase(postgres_database.dsn, postgres_database.schema_prefix)) as db:
        migrated = Store(tmp_path, database=db)
        assert migrated.get_html_document(shared["id"]) == shared
        current = migrated.get_html_document(first["id"])
        assert current["display_name"] == "Edited title"
        assert current["html_filename"] == "original.htm"
        assert current["html_version"] == first["html_version"]
        migrated.prune_html_originals([first["id"]])
        assert migrated.get_html_document(first["id"])["html_filename"] == "original.htm"
        assert migrated.find_html_document_alias(original["id"]) == first["id"]


def test_pdf_unlink_migration_keeps_legacy_files_and_review_history(postgres_database, tmp_path):
    store = Store(tmp_path, database=postgres_database)
    unpinned_bytes = b"%PDF-1.4 unpinned legacy PDF"
    pinned_bytes = b"%PDF-1.4 retained legacy PDF"
    unpinned, _ = store.save_file("legacy.pdf", "application/pdf", unpinned_bytes)
    pinned, _ = store.save_file(
        "retained.pdf",
        "application/pdf",
        pinned_bytes,
        retain=True,
        library_metadata={"document_type": "report", "intake_source": "manual_upload"},
    )
    store.rename_library_file(pinned["id"], "Renamed PDF")
    first = store.save_html_document("document.html", b"<p>Original</p>")
    original_id = first["html_file_id"]
    edited = store.update_html_document(
        first["id"], "<p>Saved review</p>", expected_version=first["html_version"]
    )
    second = store.create_html_document(edited["html_file_id"])
    third = store.create_html_document(edited["html_file_id"])
    note = store.save_chat_message(
        first["id"],
        "note",
        role="user",
        content="Legacy review chat",
        status="complete",
        metadata_json={},
    )
    runs = RunStore(postgres_database)
    run_id = runs.begin_turn(first["id"], "migration-turn", "Legacy review request")
    run = runs.get(run_id)
    owner = AuthService(postgres_database).register("owner", "Abc123").user["id"]
    local_ids = [f"html:{first['id']}", f"file:{unpinned['id']}", f"file:{pinned['id']}"]
    ids = LibraryIdStore(postgres_database).ids_for(owner, local_ids)
    cases = {case["id"]: store.get_html_document(case["id"]) for case in (first, second, third)}
    lease = store.edit_lease(
        first["id"],
        actor_id="original-editor",
        lease_id="old-lease",
        display_name="Held across the migration",
        acquire=True,
    )
    assert lease["acquired"]
    standalone = store.save_html_document("standalone.html", b"<p>Originally a file only</p>")
    with store._write_connection() as db:
        db.execute("DELETE FROM html_documents WHERE id=?", (standalone["id"],))
        db.executescript(
            """
            ALTER TABLE html_documents RENAME TO review_cases;
            ALTER TABLE review_cases ADD COLUMN preserve_html_pin BOOLEAN NOT NULL DEFAULT FALSE;
            ALTER TABLE html_document_file_aliases RENAME TO review_html_aliases;
            ALTER TABLE html_document_edit_leases RENAME TO review_edit_leases;
            ALTER TABLE review_html_aliases RENAME COLUMN document_id TO review_case_id;
            ALTER TABLE review_edit_leases RENAME COLUMN document_id TO review_case_id;
            ALTER TABLE chat_messages RENAME COLUMN document_id TO review_case_id;
            ALTER TABLE review_html_aliases ADD CONSTRAINT review_html_aliases_review_case_id_fkey
                FOREIGN KEY (review_case_id) REFERENCES review_cases(id) ON DELETE CASCADE;
            ALTER INDEX html_documents_original_html RENAME TO review_cases_original_html;
            ALTER INDEX html_documents_html_file_idx RENAME TO review_cases_html_file_idx;
            ALTER INDEX chat_messages_document_sequence RENAME TO chat_messages_case_sequence;
            """
        )
        db.execute(
            "INSERT INTO review_html_aliases(original_file_id, review_case_id) VALUES(?,?)",
            (original_id, first["id"]),
        )
        pin_before = dict(
            db.execute("SELECT * FROM library_files WHERE file_id=?", (pinned["id"],)).fetchone()
        )
        db.execute("ALTER TABLE review_cases ADD COLUMN pdf_file_id TEXT REFERENCES files(id)")
        db.execute("CREATE INDEX review_cases_pdf_file_idx ON review_cases(pdf_file_id)")
        db.execute(
            "UPDATE review_cases SET pdf_file_id=? WHERE id IN (?,?)",
            (unpinned["id"], first["id"], second["id"]),
        )
        db.execute("UPDATE review_cases SET pdf_file_id=? WHERE id=?", (pinned["id"], third["id"]))
        db.execute("DELETE FROM schema_migrations WHERE version IN (10, 11)")

    for _ in range(2):
        restarted_database = PostgresDatabase(
            postgres_database.dsn, postgres_database.schema_prefix
        )
        try:
            restarted = Store(tmp_path, database=restarted_database)
            assert {case_id: restarted.get_html_document(case_id) for case_id in cases} == cases
            assert restarted.get_html_document_snapshot(first["id"])["html"] == edited["html"]
            assert restarted.get_chat_message(first["id"], "note") == note
            assert restarted.find_html_document_alias(original_id) == first["id"]
            promoted_id = restarted.find_html_document_alias(standalone["html_file_id"])
            assert (
                restarted.get_html_document(promoted_id)["html_file_id"]
                == standalone["html_file_id"]
            )
            assert restarted.edit_lease(
                first["id"],
                actor_id="other",
                lease_id="other-window",
                display_name="Other",
                acquire=True,
            ) == {"acquired": False, "editor": lease["editor"], "version": lease["version"]}
            assert RunStore(restarted_database).get(run_id) == run
            assert LibraryIdStore(restarted_database).ids_for(owner, local_ids) == ids
            for pdf, payload in ((unpinned, unpinned_bytes), (pinned, pinned_bytes)):
                file = restarted.get_library_file(pdf["id"])
                assert file["retained"] is True
                assert file["document_id"] is None
                assert file["pending_upload_at"] is None
                assert restarted.file_path(pdf["id"]).read_bytes() == payload
            with closing(restarted._connect()) as db:
                assert "pdf_file_id" not in table_columns(db, "html_documents")
                assert not table_columns(db, "review_cases")
                assert "document_id" in table_columns(db, "chat_messages")
                assert not restarted.find_html_document_alias(edited["html_file_id"])
                assert (
                    db.execute("SELECT to_regclass('review_cases_pdf_file_idx')").fetchone()[0]
                    is None
                )
                assert (
                    db.execute(
                        "SELECT COUNT(*) FROM schema_migrations WHERE version=10"
                    ).fetchone()[0]
                    == 1
                )
                assert (
                    db.execute(
                        "SELECT added_at FROM library_files WHERE file_id=?", (unpinned["id"],)
                    ).fetchone()[0]
                    == unpinned["created_at"]
                )
                assert (
                    dict(
                        db.execute(
                            "SELECT * FROM library_files WHERE file_id=?", (pinned["id"],)
                        ).fetchone()
                    )
                    == pin_before
                )
        finally:
            restarted_database.close()
