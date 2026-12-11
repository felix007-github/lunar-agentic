"""Display names are local metadata, independent of shared bytes and group names."""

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
    original = save(store, "original.html", HTML)
    before_file, before_pin = store.get_file(original["id"]), pin(store, original["id"])
    store.rename_library_file(original["id"], "法规摘要.html")
    assert pin(store, original["id"])["display_name"] == "法规摘要.html"
    assert without_name(pin(store, original["id"])) == without_name(before_pin)
    assert without_name(store.get_file(original["id"])) == without_name(before_file)
    assert store.file_path(original["id"]).read_bytes() == HTML
    duplicate = save(store, "another-name.html", HTML, provenance=SECOND)
    assert duplicate["id"] == original["id"]
    reopened = Store(tmp_path, database=store.database)
    assert files(reopened)[original["id"]]["display_name"] == "法规摘要.html"
    assert without_name(pin(reopened, original["id"])) == without_name(before_pin)
    assert without_name(reopened.get_file(original["id"])) == without_name(before_file)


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


@pytest.mark.parametrize("shared", ["pdf", "html", "both"])
def test_group_rename_is_independent_of_other_cases_using_the_same_files(tmp_path, shared):
    store = Store(tmp_path)
    pdf = save(store, "shared.pdf", PDF)
    html = save(store, "shared.html", HTML)
    other_pdf = pdf if shared in {"pdf", "both"} else save(store, "other.pdf", PDF + b" other")
    other_html = (
        html if shared in {"html", "both"} else save(store, "other.html", b"<p>Other HTML</p>")
    )
    first = store.create_review_case(pdf["id"], html["id"], library_metadata=FIRST)
    second = store.create_review_case(other_pdf["id"], other_html["id"], library_metadata=SECOND)
    first_before = store.get_review_case(first["id"])
    second_before = store.get_review_case(second["id"])
    files_before = files(store)
    store.rename_review_case(first["id"], "甲组法规整理")
    current = store.get_review_case(first["id"])
    assert current["display_name"] == "甲组法规整理"
    assert without_name(current) == without_name(first_before)
    assert store.get_review_case(second["id"]) == second_before
    assert files(store) == files_before
    store.rename_review_case(second["id"], "乙组独立名称")
    assert store.get_review_case(first["id"])["display_name"] == "甲组法规整理"
    assert without_name(store.get_review_case(second["id"])) == without_name(second_before)
    cases, total = store.list_review_cases()
    assert total == 2
    assert {case["id"]: case["display_name"] for case in cases} == {
        first["id"]: "甲组法规整理",
        second["id"]: "乙组独立名称",
    }
    assert files(store) == files_before


def test_file_aliases_of_a_review_reject_rename_without_creating_pins(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "source.pdf", PDF, retain=False)
    html = save(store, "source.html", HTML, retain=False)
    case = store.create_review_case(pdf["id"], html["id"])
    before = files(store)
    for row in (pdf, html):
        with pytest.raises(ServiceError) as failure:
            store.rename_library_file(row["id"], "不应写入")
        assert failure.value.status == 409 and "分组" in failure.value.message
        assert pin(store, row["id"]) is None
    assert files(store) == before
    assert store.get_review_case(case["id"])["display_name"] is None


def test_repeated_pair_upload_preserves_the_groups_name_and_original_metadata(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "source.pdf", PDF)
    html = save(store, "source.html", HTML)
    case = store.create_review_case(
        pdf["id"], html["id"], reuse_existing=True, library_metadata=FIRST
    )
    store.rename_review_case(case["id"], "已确认的资料组")
    before = store.get_review_case(case["id"])
    repeated = store.create_review_case(
        pdf["id"], html["id"], reuse_existing=True, library_metadata=SECOND
    )
    assert repeated["id"] == case["id"] and repeated["display_name"] == "已确认的资料组"
    assert store.get_review_case(case["id"]) == before
    assert store.list_review_cases()[1] == 1


def test_prior_file_names_do_not_replace_group_names_or_physical_source_filenames(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "physical.pdf", PDF)
    html = save(store, "physical.html", HTML)
    store.rename_library_file(pdf["id"], "单独的源文件.pdf")
    store.rename_library_file(html["id"], "单独的渲染文件.html")
    case = store.create_review_case(pdf["id"], html["id"], library_metadata=FIRST)
    assert case["display_name"] is None
    store.rename_review_case(case["id"], "分组有自己的名字")
    current = store.get_review_case(case["id"])
    assert current["pdf_filename"] == "physical.pdf"
    assert current["html_filename"] == "physical.html"
    assert files(store)[pdf["id"]]["display_name"] == "单独的源文件.pdf"
    assert files(store)[html["id"]]["display_name"] == "单独的渲染文件.html"


def test_saved_html_and_review_deletion_do_not_copy_the_group_name_to_files(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "source.pdf", PDF)
    original = save(store, "source.html", HTML)
    store.rename_library_file(original["id"], "独立底稿.html")
    case = store.create_review_case(pdf["id"], original["id"], library_metadata=FIRST)
    store.rename_review_case(case["id"], "组名只属于案例")
    updated = store.update_review_case_html(
        case["id"],
        "<p>A new saved version</p>",
        expected_version=store.get_review_case(case["id"])["html_version"],
    )
    assert updated["display_name"] == "组名只属于案例"
    assert updated["html_file_id"] != original["id"]
    assert original["id"] not in files(store)
    assert files(store)[updated["html_file_id"]]["display_name"] is None
    store.delete_review_case(case["id"], retain_files=True)
    rows = files(store)
    assert rows[pdf["id"]]["display_name"] is None
    assert rows[updated["html_file_id"]]["display_name"] is None
    assert original["id"] not in rows
    assert all(row["review_case_id"] is None for row in rows.values())
    assert all({key: row[key] for key in FIRST} == FIRST for row in rows.values())


def test_deleting_a_renamed_unpinned_case_retains_sources_without_a_display_name(tmp_path):
    store = Store(tmp_path)
    pdf = save(store, "source.pdf", PDF, retain=False)
    html = save(store, "source.html", HTML, retain=False)
    case = store.create_review_case(pdf["id"], html["id"], library_metadata=SECOND)
    store.rename_review_case(case["id"], "不能复制到共享文件的组名")
    store.delete_review_case(case["id"], retain_files=True)
    assert all(row["display_name"] is None for row in files(store).values())
    assert all({key: row[key] for key in SECOND} == SECOND for row in files(store).values())


def test_edit_to_a_previously_named_html_keeps_its_name_and_the_groups_independent_name(tmp_path):
    store = Store(tmp_path)
    existing = save(store, "existing.html", HTML)
    store.rename_library_file(existing["id"], "已命名的底稿.html")
    pdf = save(store, "source.pdf", PDF, provenance=SECOND)
    initial = save(store, "source.html", b"<p>Before replacement</p>", provenance=SECOND)
    case = store.create_review_case(pdf["id"], initial["id"], library_metadata=SECOND)
    store.rename_review_case(case["id"], "另一份独立资料")
    updated = store.update_review_case_html(
        case["id"],
        HTML.decode(),
        expected_version=store.get_review_case(case["id"])["html_version"],
    )
    assert updated["html_file_id"] == existing["id"]
    assert updated["display_name"] == "另一份独立资料"
    assert files(store)[existing["id"]]["display_name"] == "已命名的底稿.html"
    assert {key: files(store)[existing["id"]][key] for key in FIRST} == FIRST
    assert {key: updated[key] for key in SECOND} == SECOND


def test_unknown_file_and_group_renames_leave_existing_resources_untouched(tmp_path):
    store = Store(tmp_path)
    original = save(store, "source.html", HTML)
    before = files(store)
    for rename, identifier in (
        (store.rename_library_file, "f" * 64),
        (store.rename_review_case, "f" * 32),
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
    case = store.create_review_case(pdf["id"], html["id"], library_metadata=FIRST)
    before_files = files(store)
    before_case = store.get_review_case(case["id"])
    assert all(row["display_name"] is None for row in before_files.values())
    assert before_case["display_name"] is None
    with store._write_connection() as connection:
        for table in ("library_files", "review_cases"):
            connection.raw.execute(
                sql.SQL("ALTER TABLE {} DROP COLUMN display_name").format(sql.Identifier(table))
            )
    for _attempt in range(2):
        reopened = Store(tmp_path, database=store.database)
        assert files(reopened) == before_files
        assert reopened.get_review_case(case["id"]) == before_case
        assert reopened.list_review_cases()[0][0]["display_name"] is None
        assert reopened.file_path(pdf["id"]).read_bytes() == PDF
        assert reopened.file_path(html["id"]).read_bytes() == HTML
