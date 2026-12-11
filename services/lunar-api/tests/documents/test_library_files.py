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


def test_deleting_case_keeps_retained_resources_until_explicit_library_delete(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    html, _ = store.save_file("source.html", "text/html", HTML, retain=True)
    case = store.create_review_case(pdf["id"], html["id"])
    assert {row["review_case_id"] for row in store.list_files()} == {case["id"]}

    store.delete_review_case(case["id"])
    assert {row["review_case_id"] for row in store.list_files()} == {None}
    for identifier in (pdf["id"], html["id"]):
        assert store.file_path(identifier).is_file()
        store.delete_library_file(identifier)
        assert not (store.files_dir / identifier).exists()
    assert store.list_files() == []
    assert file_count(store, "library_files") == 0


def test_data_bank_review_delete_retains_legacy_files_and_cascades_only_chat(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("legacy.pdf", "application/pdf", PDF)
    html, _ = store.save_file("legacy.html", "text/html", HTML)
    case = store.create_review_case(pdf["id"], html["id"])
    store.save_chat_message(
        case["id"],
        "legacy-user-message",
        role="user",
        content="Keep the source after deleting this review.",
        status="complete",
        metadata_json={},
    )
    backdate(store, [pdf["id"], html["id"]])
    assert file_count(store, "library_files") == 0

    store.delete_review_case(case["id"], retain_files=True)

    assert store.list_review_cases()[1] == 0
    assert file_count(store, "library_files") == 2
    assert store.cleanup_unreferenced_files(dry_run=False)["candidate_count"] == 0
    assert store.file_path(pdf["id"]).read_bytes() == PDF
    assert store.file_path(html["id"]).read_bytes() == HTML
    assert all(row["retained"] and row["review_case_id"] is None for row in store.list_files())
    with closing(store._connect()) as connection:
        assert connection.execute("SELECT COUNT(*) FROM chat_messages").fetchone()[0] == 0


def test_saved_html_keeps_only_latest_version_durable_after_case_deletion(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    html, _ = store.save_file("source.html", "text/html", HTML, retain=True)
    case = store.create_review_case(pdf["id"], html["id"])
    updated = store.update_review_case_html(
        case["id"],
        "<p>Edited durable HTML</p>",
        expected_version=store.get_review_case(case["id"])["html_version"],
    )
    latest = updated["html_file_id"]
    assert latest != html["id"]
    assert file_count(store, "library_files") == 2
    assert not (store.files_dir / html["id"]).exists()

    store.delete_review_case(case["id"])
    backdate(store, [pdf["id"], latest])
    assert store.cleanup_unreferenced_files(dry_run=False)["candidate_count"] == 0
    with pytest.raises(FileNotFoundInStore):
        store.file_path(html["id"])
    assert store.file_path(latest).read_text() == "<p>Edited durable HTML</p>"
    assert all(row["retained"] for row in store.list_files())


def test_standalone_html_review_reopens_latest_save_without_leaking_old_versions(tmp_path):
    store = Store(tmp_path)
    original, _ = store.save_file(
        "original.html",
        "text/html",
        HTML,
        retain=True,
        library_metadata={"document_type": "law", "intake_source": "manual_upload"},
    )
    store.rename_library_file(original["id"], "Renamed material")
    original_item = store.get_library_file(original["id"])
    assert original_item["display_name"] == "Renamed material"
    assert original_item["intake_source"] == "manual_upload"
    assert original_item["review_case_id"] is None

    with ThreadPoolExecutor(2) as workers:
        first, second = workers.map(store.open_html_review, [original["id"]] * 2)
    assert first == second
    assert first["pdf_file_id"] is None
    assert first["display_name"] == "Renamed material"
    assert first["document_type"] == "law"
    assert store.list_review_cases() == ([first], 1)

    draft = store.update_review_case_html(
        first["id"],
        "<p>First edit</p>",
        expected_version=store.get_review_case(first["id"])["html_version"],
    )
    assert store.retain_all_files() == 0
    latest = store.update_review_case_html(
        first["id"],
        "<p>Second edit</p>",
        expected_version=store.get_review_case(first["id"])["html_version"],
    )
    assert store.open_html_review(original["id"]) == {
        key: value for key, value in latest.items() if key not in {"html", "files"}
    }
    rows = {row["id"]: row for row in store.list_files()}
    for identifier in (latest["html_file_id"],):
        assert store.get_library_file(identifier) == rows[identifier]
        assert rows[identifier]["review_case_id"] == first["id"]
    with pytest.raises(FileNotFoundInStore):
        store.get_library_file(draft["html_file_id"])
    with pytest.raises(FileNotFoundInStore):
        store.get_library_file(original["id"])
    assert not (store.files_dir / original["id"]).exists()

    store.delete_review_case(first["id"], retain_files=True)
    with pytest.raises(FileNotFoundInStore):
        store.file_path(original["id"])
    assert store.file_path(latest["html_file_id"]).read_bytes() == b"<p>Second edit</p>"
    assert all(row["retained"] and row["review_case_id"] is None for row in store.list_files())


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
    html, _ = store.save_file("source.html", "text/html", HTML, retain=True)
    cases = [store.create_review_case(pdf["id"], html["id"]) for _ in range(2)]
    with store._write_connection() as connection:
        connection.execute("UPDATE review_cases SET created_at=?", (OLD,))
    assert {row["review_case_id"] for row in store.list_files()} == {
        min(case["id"] for case in cases)
    }
    for case in cases:
        with pytest.raises(ServiceError) as failure:
            store.delete_library_file(html["id"])
        assert failure.value.status == 409
        assert store.file_path(html["id"]).read_bytes() == HTML
        store.delete_review_case(case["id"])
    store.delete_library_file(html["id"])
    assert file_count(store, "library_files") == 1
    assert store.file_path(pdf["id"]).read_bytes() == PDF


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
    left, _ = first.save_file("first.html", "text/html", HTML, retain=True)
    right, _ = second.save_file("second.html", "text/html", HTML, retain=True)
    assert left["id"] == right["id"]
    assert [row["filename"] for row in first.list_files()] == ["first.html"]
    assert [row["filename"] for row in second.list_files()] == ["second.html"]
    second.delete_library_file(right["id"])
    assert second.list_files() == []
    assert first.file_path(left["id"]).read_bytes() == HTML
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


def test_identical_library_pair_reuses_the_first_case_without_changing_legacy_creation(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    html, _ = store.save_file("source.html", "text/html", HTML, retain=True)
    first = store.create_review_case(pdf["id"], html["id"], reuse_existing=True)
    repeated = store.create_review_case(pdf["id"], html["id"], reuse_existing=True)
    assert repeated == first
    assert store.list_review_cases()[1] == 1
    legacy = store.create_review_case(pdf["id"], html["id"])
    assert legacy["id"] != first["id"]
    assert store.list_review_cases()[1] == 2
    assert store.create_review_case(pdf["id"], html["id"], reuse_existing=True) == first


def test_concurrent_library_pair_uploads_create_only_one_review_case(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("source.pdf", "application/pdf", PDF, retain=True)
    html, _ = store.save_file("source.html", "text/html", HTML, retain=True)
    with ThreadPoolExecutor(max_workers=4) as executor:
        cases = list(
            executor.map(
                lambda _index: store.create_review_case(pdf["id"], html["id"], reuse_existing=True),
                range(8),
            )
        )
    assert len({case["id"] for case in cases}) == 1
    assert store.list_review_cases()[1] == 1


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
