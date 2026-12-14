"""Display names belong to each HTML document or independent PDF."""

from contextlib import closing

import pytest
from psycopg import sql

from lunar_api.common.errors import ServiceError
from tests.database import Store

PDF = b"%PDF-1.4 display-name fixture"
HTML = b"<p>Original display-name fixture</p>"
FIRST = {"uploader_id": "a" * 32, "uploader_name": "Alice", "document_type": "law"}
SECOND = {"uploader_id": "b" * 32, "uploader_name": "Bob", "document_type": "report"}


def save(store, name, content, *, retain=True, provenance=FIRST):
    file_type = "application/pdf" if name.endswith(".pdf") else "text/html"
    return store.save_file(name, file_type, content, retain=retain, library_metadata=provenance)[0]


def files(store):
    return {row["id"]: row for row in store.list_files()}


def pin(store, identifier):
    with closing(store._connect()) as connection:
        row = connection.execute(
            "SELECT * FROM library_files WHERE file_id=?", (identifier,)
        ).fetchone()
        return dict(row) if row else None


def without_name(row):
    return {
        key: value
        for key, value in row.items()
        if key not in {"display_name", "last_modified_at", "last_modified_by"}
    }


def test_standalone_rename_persists_without_changing_provenance_bytes_or_timestamps(tmp_path):
    store = Store(tmp_path)
    original = store.save_html_document("original.html", HTML, library_metadata=FIRST)
    file_id = original["html_file_id"]
    before_file, before_pin = store.get_file(file_id), pin(store, file_id)
    store.rename_html_document(original["id"], "法规摘要.html")
    renamed = store.get_html_document(original["id"])
    assert renamed["display_name"] == "法规摘要.html"
    assert without_name(renamed) == without_name(original)
    assert pin(store, file_id) == before_pin
    assert store.get_file(file_id) == before_file
    assert store.file_path(file_id).read_bytes() == HTML
    duplicate = store.save_html_document("another-name.html", HTML, library_metadata=SECOND)
    assert duplicate["id"] == original["id"]
    reopened = Store(tmp_path, database=store.database)
    assert reopened.get_html_document(original["id"]) == renamed
    assert pin(reopened, file_id) == before_pin
    assert reopened.get_file(file_id) == before_file


def test_renaming_an_unpinned_standalone_retains_it_without_claiming_its_upload_metadata(tmp_path):
    store = Store(tmp_path)
    original = save(store, "legacy.pdf", PDF, retain=False, provenance=None)
    assert pin(store, original["id"]) is None
    before = store.get_file(original["id"])
    store.rename_library_file(original["id"], "历史资料.pdf")
    current = files(store)[original["id"]]
    assert current["display_name"] == "历史资料.pdf" and current["retained"] is True
    assert {key: current[key] for key in FIRST} == dict.fromkeys(FIRST)
    assert current["created_at"] == before["created_at"]
    assert current["filename"] == "legacy.pdf" and current["id"] == before["id"]
    assert store.get_file(original["id"])["pending_upload_at"] is None
    assert store.file_path(original["id"]).read_bytes() == PDF


@pytest.mark.parametrize("share_html", [True, False])
def test_review_rename_is_independent_of_other_cases_and_source_files(tmp_path, share_html):
    store = Store(tmp_path)
    html = save(store, "shared.html", HTML, retain=False)
    other_html = (
        html if share_html else save(store, "other.html", b"<p>Other HTML</p>", retain=False)
    )
    first = store.create_html_document(html["id"], library_metadata=FIRST)
    second = store.create_html_document(other_html["id"], library_metadata=SECOND)
    first_before = store.get_html_document(first["id"])
    second_before = store.get_html_document(second["id"])
    files_before = files(store)
    store.rename_html_document(first["id"], "甲组法规整理")
    current = store.get_html_document(first["id"])
    assert current["display_name"] == "甲组法规整理"
    assert without_name(current) == without_name(first_before)
    assert store.get_html_document(second["id"]) == second_before
    assert files(store) == files_before
    store.rename_html_document(second["id"], "乙组独立名称")
    assert store.get_html_document(first["id"])["display_name"] == "甲组法规整理"
    assert without_name(store.get_html_document(second["id"])) == without_name(second_before)
    cases, total = store.list_html_documents()
    assert total == 2
    assert {case["id"]: case["display_name"] for case in cases} == {
        first["id"]: "甲组法规整理",
        second["id"]: "乙组独立名称",
    }
    assert files(store) == files_before


def test_reviewed_html_rejects_file_rename_and_pdf_can_be_renamed(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "source.pdf", PDF, retain=False)
    html = save(store, "source.html", HTML, retain=False)
    case = store.create_html_document(html["id"])
    before = files(store)
    with pytest.raises(ServiceError) as failure:
        store.rename_library_file(html["id"], "不应写入")
    assert failure.value.status == 409 and "HTML 资料" in failure.value.message
    assert pin(store, html["id"]) is None
    assert files(store) == before
    store.rename_library_file(pdf["id"], "独立 PDF")
    assert pin(store, pdf["id"])["display_name"] == "独立 PDF"
    assert store.get_html_document(case["id"])["display_name"] is None


def test_reopening_html_preserves_its_document_name_and_original_metadata(tmp_path):
    store = Store(tmp_path)
    case = store.save_html_document("source.html", HTML, library_metadata=FIRST)
    store.rename_html_document(case["id"], "已确认的资料组")
    before = store.get_html_document(case["id"])
    repeated = Store(tmp_path, database=store.database).get_html_document(case["id"])
    assert repeated["id"] == case["id"] and repeated["display_name"] == "已确认的资料组"
    assert store.get_html_document(case["id"]) == before
    assert store.list_html_documents()[1] == 1


def test_prior_file_names_do_not_replace_group_names_or_physical_source_filenames(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "physical.pdf", PDF)
    html = store.save_html_document("physical.html", HTML, library_metadata=FIRST)
    store.rename_library_file(pdf["id"], "单独的源文件.pdf")
    store.rename_html_document(html["id"], "单独的渲染文件.html")
    case = store.create_html_document(html["html_file_id"], library_metadata=FIRST)
    assert case["display_name"] is None
    store.rename_html_document(case["id"], "分组有自己的名字")
    current = store.get_html_document(case["id"])
    assert "pdf_filename" not in current
    assert current["html_filename"] == "physical.html"
    assert files(store)[pdf["id"]]["display_name"] == "单独的源文件.pdf"
    assert store.get_html_document(html["id"])["display_name"] == "单独的渲染文件.html"


def test_save_does_not_copy_the_document_name_to_files_and_delete_leaves_pdf(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "source.pdf", PDF)
    case = store.save_html_document("source.html", HTML, library_metadata=FIRST)
    store.rename_html_document(case["id"], "组名只属于案例")
    updated = store.update_html_document(
        case["id"],
        "<p>A new saved version</p>",
        expected_version=store.get_html_document(case["id"])["html_version"],
    )
    assert updated["display_name"] == "组名只属于案例"
    assert updated["html_file_id"] != case["html_file_id"]
    assert case["html_file_id"] not in files(store)
    assert files(store)[updated["html_file_id"]]["display_name"] is None
    store.delete_html_document(case["id"])
    rows = files(store)
    assert rows[pdf["id"]]["display_name"] is None
    assert set(rows) == {pdf["id"]}
    assert all(row["document_id"] is None for row in rows.values())
    assert all({key: row[key] for key in FIRST} == FIRST for row in rows.values())


def test_edit_to_a_previously_named_html_keeps_its_name_and_the_groups_independent_name(tmp_path):
    store = Store(tmp_path)
    existing = store.save_html_document("existing.html", HTML, library_metadata=FIRST)
    store.rename_html_document(existing["id"], "已命名的底稿.html")
    case = store.save_html_document(
        "source.html", b"<p>Before replacement</p>", library_metadata=SECOND
    )
    store.rename_html_document(case["id"], "另一份独立资料")
    updated = store.update_html_document(
        case["id"],
        HTML.decode(),
        expected_version=store.get_html_document(case["id"])["html_version"],
    )
    assert updated["html_file_id"] == existing["html_file_id"]
    assert updated["display_name"] == "另一份独立资料"
    assert store.get_html_document(existing["id"])["display_name"] == "已命名的底稿.html"
    assert {key: files(store)[existing["html_file_id"]][key] for key in FIRST} == FIRST
    assert {key: updated[key] for key in SECOND} == SECOND


def test_unknown_file_and_group_renames_leave_existing_resources_untouched(tmp_path):
    store = Store(tmp_path)
    original = save(store, "source.html", HTML)
    before = files(store)
    for rename, identifier in (
        (store.rename_library_file, "f" * 64),
        (store.rename_html_document, "f" * 32),
    ):
        with pytest.raises(ServiceError) as failure:
            rename(identifier, "不应创建的资料")
        assert failure.value.status == 404
    assert files(store) == before
    assert pin(store, original["id"])["display_name"] is None


def test_legacy_display_name_migration_is_nullable_idempotent_and_preserves_existing_metadata(
    tmp_path,
):
    store = Store(tmp_path)
    assert store.database.schema_prefix.startswith("test_case_")
    pdf = save(store, "source.pdf", PDF)
    html = save(store, "source.html", HTML)
    case = store.create_html_document(html["id"], library_metadata=FIRST)
    before_files = files(store)
    before_case = store.get_html_document(case["id"])
    assert all(row["display_name"] is None for row in before_files.values())
    assert before_case["display_name"] is None
    with store._write_connection() as connection:
        for table in ("library_files", "html_documents"):
            connection.raw.execute(
                sql.SQL("ALTER TABLE {} DROP COLUMN display_name").format(sql.Identifier(table))
            )
    for _attempt in range(2):
        reopened = Store(tmp_path, database=store.database)
        assert files(reopened) == before_files
        assert reopened.get_html_document(case["id"]) == before_case
        assert reopened.list_html_documents()[0][0]["display_name"] is None
        assert reopened.file_path(pdf["id"]).read_bytes() == PDF
        assert reopened.file_path(html["id"]).read_bytes() == HTML
