"""Permanent Data Bank references share the normal per-user file transaction."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg import sql

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.store import FileNotFoundInStore
from tests.database import Store

PDF = b"%PDF-1.4 retained data bank fixture"
HTML = b"<p>Retained original HTML</p>"
OLD = (datetime.now(UTC) - timedelta(days=4)).isoformat()


def backdate(store, identifiers):
    with store._write_connection() as connection:
        for identifier in identifiers:
            connection.execute(
                "UPDATE files SET created_at=?,pending_upload_at=NULL WHERE id=?",
                (OLD, identifier),
            )


def file_count(store, table):
    assert table in {"files", "library_files"}
    with closing(store._connect()) as connection:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_library_reference_protects_expired_files_while_temporary_upload_is_reclaimed(tmp_path):
    store = Store(tmp_path)
    retained, _ = store.save_file("retained.html", "text/html", HTML, retain=True)
    temporary, _ = store.save_file("temporary.pdf", "application/pdf", PDF)
    backdate(store, [retained["id"], temporary["id"]])

    preview = store.cleanup_unreferenced_files()
    assert [row["file_id"] for row in preview["candidates"]] == [temporary["id"]]
    applied = store.cleanup_unreferenced_files(dry_run=False)
    assert applied["removed_contents"] == 1
    assert store.file_path(retained["id"]).read_bytes() == HTML
    with pytest.raises(FileNotFoundInStore):
        store.get_file(temporary["id"])


def test_deleting_one_document_keeps_independent_resources(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    html = store.save_html_document("source.html", HTML)
    case = store.create_html_document(html["html_file_id"])
    assert store.get_library_file(html["html_file_id"])["document_id"] == html["id"]
    assert store.get_library_file(pdf["id"])["document_id"] is None

    store.delete_html_document(case["id"])
    assert {row["document_id"] for row in store.list_files()} == {None, html["id"]}
    assert store.file_path(html["html_file_id"]).read_bytes() == HTML
    assert store.file_path(pdf["id"]).read_bytes() == PDF
    store.delete_html_document(html["id"])
    store.delete_library_file(pdf["id"])
    assert store.list_files() == []
    assert file_count(store, "library_files") == 0


def test_deleting_case_removes_unpinned_html_and_its_chat(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("independent.pdf", "application/pdf", PDF, retain=True)
    html, _ = store.save_file("legacy.html", "text/html", HTML)
    case = store.create_html_document(html["id"])
    store.save_chat_message(
        case["id"],
        "legacy-user-message",
        role="user",
        content="This message belongs to the deleted review.",
        status="complete",
        metadata_json={},
    )
    backdate(store, [pdf["id"], html["id"]])
    assert file_count(store, "library_files") == 1

    store.delete_html_document(case["id"])

    assert store.list_html_documents()[1] == 0
    assert file_count(store, "library_files") == 1
    assert store.file_path(pdf["id"]).read_bytes() == PDF
    with pytest.raises(FileNotFoundInStore):
        store.file_path(html["id"])
    assert not (store.files_dir / html["id"]).exists()
    with closing(store._connect()) as connection:
        assert connection.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 0


def test_saved_html_leaves_no_old_or_current_bytes_after_document_deletion(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    case = store.save_html_document("source.html", HTML)
    updated = store.update_html_document(
        case["id"],
        "<p>Edited durable HTML</p>",
        expected_version=store.get_html_document(case["id"])["html_version"],
    )
    latest = updated["html_file_id"]
    assert latest != case["html_file_id"]
    assert file_count(store, "library_files") == 2
    assert not (store.files_dir / case["html_file_id"]).exists()

    store.delete_html_document(case["id"])
    backdate(store, [pdf["id"], latest])
    assert store.cleanup_unreferenced_files(dry_run=False)["candidate_count"] == 0
    with pytest.raises(FileNotFoundInStore):
        store.file_path(case["html_file_id"])
    with pytest.raises(FileNotFoundInStore):
        store.file_path(latest)
    assert store.file_path(pdf["id"]).read_bytes() == PDF
    assert all(row["retained"] for row in store.list_files())


def test_uploaded_document_reopens_latest_save_without_leaking_old_versions(tmp_path):
    store = Store(tmp_path)
    first = store.save_html_document(
        "original.html",
        HTML,
        library_metadata={"document_type": "law", "intake_source": "manual_upload"},
    )
    original_id = first["html_file_id"]
    store.rename_html_document(first["id"], "Renamed material")
    first = store.get_html_document(first["id"])
    original_item = store.get_library_file(original_id)
    assert first["display_name"] == "Renamed material"
    assert original_item["intake_source"] == "manual_upload"
    assert original_item["document_id"] == first["id"]
    assert "pdf_file_id" not in first
    assert first["document_type"] == "law"
    assert store.list_html_documents() == ([first], 1)

    draft = store.update_html_document(
        first["id"],
        "<p>First edit</p>",
        expected_version=store.get_html_document(first["id"])["html_version"],
    )
    assert store.retain_all_files() == 0
    latest = store.update_html_document(
        first["id"],
        "<p>Second edit</p>",
        expected_version=store.get_html_document(first["id"])["html_version"],
    )
    assert store.get_html_document_snapshot(first["id"]) == latest
    rows = {row["id"]: row for row in store.list_files()}
    for identifier in (latest["html_file_id"],):
        assert store.get_library_file(identifier) == rows[identifier]
        assert rows[identifier]["document_id"] == first["id"]
    with pytest.raises(FileNotFoundInStore):
        store.get_library_file(draft["html_file_id"])
    with pytest.raises(FileNotFoundInStore):
        store.get_library_file(original_id)
    assert not (store.files_dir / original_id).exists()

    store.delete_html_document(first["id"])
    with pytest.raises(FileNotFoundInStore):
        store.file_path(original_id)
    with pytest.raises(FileNotFoundInStore):
        store.file_path(latest["html_file_id"])
    assert store.list_files() == []


def test_importing_existing_files_retains_each_once_without_changing_bytes_or_ids(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("existing.pdf", "application/pdf", PDF)
    html, _ = store.save_file("existing.html", "text/html", HTML)
    originals = {row["id"]: store.file_path(row["id"]).read_bytes() for row in (pdf, html)}
    assert store.retain_all_files() == 2
    assert store.retain_all_files() == 0
    assert file_count(store, "library_files") == 2
    assert file_count(store, "files") == 2
    assert {row["id"] for row in store.list_files()} == set(originals)
    for identifier, content in originals.items():
        assert store.file_path(identifier).read_bytes() == content
        assert store.get_file(identifier)["pending_upload_at"] is None


def test_retained_duplicate_upload_is_one_record_and_does_not_renew_library_added_time(tmp_path):
    store = Store(tmp_path)
    original, _ = store.save_file("original.html", "text/html", HTML)
    first, deduplicated = store.save_file("duplicate.html", "text/html", HTML, retain=True)
    assert deduplicated is True
    assert first["id"] == original["id"]
    assert first["filename"] == "original.html"
    assert first["pending_upload_at"] is None
    with closing(store._connect()) as connection:
        added = connection.execute("SELECT added_at FROM library_files").fetchone()[0]
    store.save_file("again.html", "text/html", HTML, retain=True)
    with closing(store._connect()) as connection:
        assert connection.execute("SELECT added_at FROM library_files").fetchone()[0] == added
    assert file_count(store, "files") == file_count(store, "library_files") == 1


def test_library_delete_checks_all_cases_and_file_listing_selects_a_stable_case(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    first = store.save_html_document("source.html", HTML)
    html_id = first["html_file_id"]
    cases = [first, store.create_html_document(html_id)]
    with store._write_connection() as connection:
        connection.execute("UPDATE html_documents SET created_at=?", (OLD,))
    assert store.get_library_file(html_id)["document_id"] == min(case["id"] for case in cases)
    assert store.get_library_file(pdf["id"])["document_id"] is None
    for case in cases:
        with pytest.raises(ServiceError) as failure:
            store.delete_library_file(html_id)
        assert failure.value.status == 409
        assert store.file_path(html_id).read_bytes() == HTML
        store.delete_html_document(case["id"])
    with pytest.raises(FileNotFoundInStore):
        store.file_path(html_id)
    assert file_count(store, "library_files") == 1
    assert store.file_path(pdf["id"]).read_bytes() == PDF


def test_failed_pdf_delete_preserves_file_and_independent_html_review(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    html, _ = store.save_file("source.html", "text/html", HTML, retain=True)
    case = store.get_html_document(store.create_html_document(html["id"])["id"])
    with store._write_connection() as connection:
        connection.execute("CREATE TABLE test_file_guard (file_id TEXT REFERENCES files(id))")
        connection.execute("INSERT INTO test_file_guard (file_id) VALUES (?)", (pdf["id"],))

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        store.delete_library_file(pdf["id"])

    assert store.get_html_document(case["id"]) == case
    assert store.get_library_file(pdf["id"])["retained"] is True
    assert store.file_path(pdf["id"]).read_bytes() == PDF


def test_failed_reviewed_html_delete_rolls_back_case_and_chat(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("legacy.pdf", "application/pdf", PDF)
    document = store.save_html_document("source.html", HTML)
    html_id, case_id = document["html_file_id"], document["id"]
    case = store.get_html_document(case_id)
    message = store.save_chat_message(
        case_id,
        "note",
        role="user",
        content="Review note must survive a failed delete.",
        status="complete",
        metadata_json={},
    )
    with store._write_connection() as connection:
        connection.execute("CREATE TABLE test_file_guard (file_id TEXT REFERENCES files(id))")
        connection.execute("INSERT INTO test_file_guard (file_id) VALUES (?)", (html_id,))

    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        store.delete_html_document(case_id)

    assert store.get_html_document(case_id) == case
    assert store.get_chat_message(case_id, "note") == message
    assert store.get_library_file(pdf["id"])["retained"] is False
    assert store.get_library_file(html_id)["retained"] is True
    assert store.file_path(pdf["id"]).read_bytes() == PDF
    assert store.file_path(html_id).read_bytes() == HTML


@pytest.mark.parametrize("identifier", ["missing", "../outside", "a" * 64])
def test_unknown_library_file_delete_returns_404_without_touching_other_content(
    tmp_path, identifier
):
    store = Store(tmp_path)
    existing, _ = store.save_file("existing.html", "text/html", HTML, retain=True)
    with pytest.raises(ServiceError) as failure:
        store.delete_library_file(identifier)
    assert failure.value.status == 404
    assert store.file_path(existing["id"]).read_bytes() == HTML


def test_same_hash_in_another_user_store_is_independently_retained_and_deleted(tmp_path):
    first = Store(tmp_path / "first-user")
    second = Store(tmp_path / "second-user")
    left = first.save_html_document("first.html", HTML)
    right = second.save_html_document("second.html", HTML)
    assert left["html_file_id"] == right["html_file_id"]
    assert left["id"] != right["id"]
    assert [row["filename"] for row in first.list_files()] == ["first.html"]
    assert [row["filename"] for row in second.list_files()] == ["second.html"]
    second.delete_html_document(right["id"])
    assert second.list_files() == []
    assert first.file_path(left["html_file_id"]).read_bytes() == HTML
    assert file_count(first, "library_files") == 1


def test_failed_retain_rolls_back_file_metadata_and_library_reference_together(
    tmp_path, monkeypatch
):
    store = Store(tmp_path)

    def fail(_connection, _identifier, library_metadata=None):
        raise RuntimeError("simulated reference failure")

    monkeypatch.setattr(store, "_retain_file", fail)
    with pytest.raises(RuntimeError, match="reference failure"):
        store.save_file("failed.html", "text/html", HTML, retain=True)
    assert file_count(store, "files") == file_count(store, "library_files") == 0
    # Filesystem writes cannot roll back; their unaddressable bytes are handled
    # by the existing disk-only orphan maintenance path.
    assert len(list(store.files_dir.iterdir())) == 1


def test_duplicate_upload_reuses_its_document_and_explicit_creation_remains_independent(tmp_path):
    store = Store(tmp_path)
    first = store.save_html_document("source.html", HTML)
    repeated = store.save_html_document("second.html", HTML)
    assert repeated == first
    assert store.list_html_documents()[1] == 1
    separate = store.create_html_document(first["html_file_id"])
    assert separate["id"] != first["id"]
    assert store.list_html_documents()[1] == 2
    assert store.get_html_document(first["id"]) == first


def test_concurrent_uploads_of_one_html_publish_one_document(tmp_path):
    store = Store(tmp_path)
    with ThreadPoolExecutor(max_workers=4) as executor:
        cases = list(executor.map(store.save_html_document, ["same.html"] * 8, [HTML] * 8))
    assert len({case["id"] for case in cases}) == 1
    assert store.list_html_documents()[1] == 1


def test_database_pin_blocks_legacy_direct_file_delete(tmp_path):
    store = Store(tmp_path)
    retained, _ = store.save_file("retained.html", "text/html", HTML, retain=True)
    with pytest.raises(psycopg.IntegrityError):
        with store._write_connection() as connection:
            connection.execute("DELETE FROM files WHERE id=?", (retained["id"],))
    assert store.file_path(retained["id"]).read_bytes() == HTML
    assert file_count(store, "library_files") == 1


def test_startup_upgrades_only_a_cascading_pin_without_deleting_data(tmp_path):
    store = Store(tmp_path)
    retained, _ = store.save_file("retained.html", "text/html", HTML, retain=True)
    constraint_name = 'legacy pin "cascade"'
    with store._write_connection() as connection:
        constraints = connection.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid='library_files'::regclass "
            "AND contype='f'"
        ).fetchall()
        assert len(constraints) == 1
        connection.raw.execute(
            sql.SQL(
                "ALTER TABLE library_files DROP CONSTRAINT {}, ADD CONSTRAINT {} "
                "FOREIGN KEY(file_id) REFERENCES files(id) ON DELETE CASCADE"
            ).format(sql.Identifier(constraints[0]["conname"]), sql.Identifier(constraint_name))
        )
    for _attempt in range(2):
        reopened = Store(tmp_path, database=store.database)
        with closing(reopened._connect()) as connection:
            constraint = connection.execute(
                "SELECT conname,confdeltype FROM pg_constraint "
                "WHERE conrelid='library_files'::regclass AND contype='f'"
            ).fetchone()
            assert constraint["conname"] == constraint_name
            assert constraint["confdeltype"] == "r"
        assert file_count(reopened, "library_files") == 1
        assert reopened.file_path(retained["id"]).read_bytes() == HTML
        with pytest.raises(psycopg.IntegrityError):
            with reopened._write_connection() as connection:
                connection.execute("DELETE FROM files WHERE id=?", (retained["id"],))
