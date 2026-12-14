"""Upload provenance belongs to each file pin and each independent HTML document."""

from contextlib import closing

from psycopg import sql

from tests.database import Store

PDF = b"%PDF-1.4 metadata fixture"
HTML = b"<p>Metadata fixture original</p>"
FIRST = {
    "uploader_id": "a" * 32,
    "uploader_name": "Alice",
    "document_type": "law",
    "intake_source": "manual_upload",
}
SECOND = {
    "uploader_id": "b" * 32,
    "uploader_name": "Bob",
    "document_type": "contract",
    "intake_source": "manual_upload",
}
UNKNOWN = dict.fromkeys(FIRST)


def metadata(row):
    return {key: row[key] for key in FIRST}


def files(store):
    return {row["id"]: row for row in store.list_files()}


def save(store, name, content, provenance=None, *, retain=True):
    file_type = "application/pdf" if name.endswith(".pdf") else "text/html"
    return store.save_file(name, file_type, content, retain=retain, library_metadata=provenance)[0]


def test_duplicate_file_upload_preserves_the_first_pin_metadata_and_added_time(tmp_path):
    store = Store(tmp_path)
    original = save(store, "original.html", HTML, FIRST)
    with closing(store._connect()) as connection:
        before = dict(connection.execute("SELECT * FROM library_files").fetchone())
    duplicate = save(store, "renamed.html", HTML, SECOND)
    assert duplicate["id"] == original["id"]
    current = files(store)[original["id"]]
    assert metadata(current) == FIRST and current["filename"] == "original.html"
    with closing(store._connect()) as connection:
        assert dict(connection.execute("SELECT * FROM library_files").fetchone()) == before
    assert store.file_path(original["id"]).read_bytes() == HTML


def test_reopening_html_keeps_document_metadata_including_unknown_history(tmp_path):
    store = Store(tmp_path)
    html = save(store, "source.html", HTML, FIRST)
    first = store.ensure_legacy_html_document(html["id"])
    repeated = store.get_html_document(first["id"])
    assert repeated == first and metadata(repeated) == FIRST
    legacy_html = save(store, "legacy.html", b"<p>Legacy unknown</p>")
    legacy = store.ensure_legacy_html_document(legacy_html["id"])
    repeated_legacy = store.get_html_document(legacy["id"])
    assert repeated_legacy == legacy and metadata(repeated_legacy) == UNKNOWN
    save(store, "legacy-again.html", b"<p>Legacy unknown</p>", SECOND)
    assert metadata(files(store)[legacy_html["id"]]) == UNKNOWN


def test_cases_sharing_html_keep_independent_uploaders_and_business_types(tmp_path):
    store = Store(tmp_path)
    html = save(store, "shared.html", HTML, FIRST)
    first = store.get_html_document(files(store)[html["id"]]["document_id"])
    second = store.create_html_document(html["id"], library_metadata=SECOND)
    assert first["id"] != second["id"]
    assert metadata(store.get_html_document(first["id"])) == FIRST
    assert metadata(store.get_html_document(second["id"])) == SECOND
    cases, total = store.list_html_documents()
    assert total == 2
    assert {case["id"]: metadata(case) for case in cases} == {
        first["id"]: FIRST,
        second["id"]: SECOND,
    }
    assert metadata(files(store)[html["id"]]) == FIRST


def test_saved_html_inherits_its_case_metadata_instead_of_the_shared_files_metadata(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "source.pdf", PDF, FIRST)
    original = save(store, "source.html", HTML, FIRST)
    case = store.create_html_document(original["id"], library_metadata=SECOND)
    edited = store.update_html_document(
        case["id"],
        "<p>Derived for Bob's case</p>",
        expected_version=store.get_html_document(case["id"])["html_version"],
    )
    assert edited["html_file_id"] != original["id"]
    assert metadata(edited) == SECOND
    rows = files(store)
    assert metadata(rows[edited["html_file_id"]]) == SECOND
    assert metadata(rows[original["id"]]) == FIRST
    assert metadata(rows[pdf["id"]]) == FIRST
    assert rows[edited["html_file_id"]]["retained"] is True
    assert store.file_path(original["id"]).read_bytes() == HTML


def test_edit_to_an_existing_html_hash_keeps_both_file_and_case_provenance(tmp_path):
    store = Store(tmp_path)
    existing = save(store, "existing.html", HTML, FIRST)
    case = store.save_html_document(
        "source.html", b"<p>Before editing</p>", library_metadata=SECOND
    )
    updated = store.update_html_document(
        case["id"],
        HTML.decode(),
        expected_version=store.get_html_document(case["id"])["html_version"],
    )
    assert updated["html_file_id"] == existing["id"]
    assert metadata(updated) == SECOND
    assert metadata(files(store)[existing["id"]]) == FIRST
    assert case["html_file_id"] not in files(store)
    store.delete_html_document(case["id"])
    assert metadata(files(store)[existing["id"]]) == FIRST
    assert store.file_path(existing["id"]).read_bytes() == HTML


def test_review_deletion_never_overwrites_a_previously_retained_shared_file(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "shared.pdf", PDF, FIRST)
    html = save(store, "shared.html", HTML, FIRST)
    case = store.create_html_document(html["id"], library_metadata=SECOND)
    store.delete_html_document(case["id"])
    assert metadata(files(store)[pdf["id"]]) == FIRST
    assert metadata(files(store)[html["id"]]) == FIRST


def test_legacy_import_preserves_existing_metadata_and_leaves_unknown_uploaders_unknown(tmp_path):
    store = Store(tmp_path)
    retained = save(store, "retained.html", HTML, FIRST)
    legacy = save(store, "legacy.pdf", PDF, retain=False)
    assert store.retain_all_files() == 1
    assert store.retain_all_files() == 0
    assert metadata(files(store)[retained["id"]]) == FIRST
    assert metadata(files(store)[legacy["id"]]) == UNKNOWN | {"intake_source": "existing_sync"}


def test_sync_marks_review_cases_whose_html_first_enters_the_library(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "existing.pdf", PDF, retain=False)
    html = save(store, "existing.html", HTML, retain=False)
    synced_case = store.create_html_document(html["id"])
    legacy_pdf = save(store, "legacy.pdf", PDF + b" legacy")
    legacy_html = save(store, "legacy.html", b"<p>Legacy retained</p>")
    legacy_case = store.create_html_document(legacy_html["id"])
    mixed_case = store.create_html_document(html["id"])

    assert store.retain_all_files() == 2
    assert store.retain_all_files() == 0
    assert store.get_html_document(synced_case["id"])["intake_source"] == "existing_sync"
    assert store.get_html_document(legacy_case["id"])["intake_source"] is None
    assert store.get_html_document(mixed_case["id"])["intake_source"] == "existing_sync"
    updated = store.update_html_document(
        synced_case["id"],
        "<p>Synced version edited</p>",
        expected_version=store.get_html_document(synced_case["id"])["html_version"],
    )
    assert files(store)[updated["html_file_id"]]["intake_source"] == "existing_sync"
    assert files(store)[pdf["id"]]["intake_source"] == "existing_sync"
    assert files(store)[legacy_pdf["id"]]["intake_source"] is None


def test_startup_adds_nullable_metadata_columns_without_backfilling_legacy_rows(tmp_path):
    store = Store(tmp_path)
    assert store.database.schema_prefix.startswith("test_case_")
    pdf = save(store, "legacy.pdf", PDF)
    html = save(store, "legacy.html", HTML)
    case = store.create_html_document(html["id"])
    with store._write_connection() as connection:
        before = [
            tuple(row)
            for row in connection.execute(
                "SELECT file_id,added_at FROM library_files ORDER BY file_id"
            )
        ]
        for table in ("library_files", "html_documents"):
            connection.raw.execute(
                sql.SQL(
                    "ALTER TABLE {} DROP COLUMN uploader_id, "
                    "DROP COLUMN uploader_name, DROP COLUMN document_type, "
                    "DROP COLUMN intake_source"
                ).format(sql.Identifier(table))
            )
    for _attempt in range(2):
        reopened = Store(tmp_path, database=store.database)
        assert all(metadata(row) == UNKNOWN for row in files(reopened).values())
        current = reopened.get_html_document(case["id"])
        assert metadata(current) == UNKNOWN
        assert {key: current[key] for key in case} == case
        with closing(reopened._connect()) as connection:
            assert [
                tuple(row)
                for row in connection.execute(
                    "SELECT file_id,added_at FROM library_files ORDER BY file_id"
                )
            ] == before
        assert reopened.file_path(pdf["id"]).read_bytes() == PDF
        assert reopened.file_path(html["id"]).read_bytes() == HTML
