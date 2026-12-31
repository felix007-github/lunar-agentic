"""An HTML document owns its latest version and can share stored bytes."""

from contextlib import closing

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.store import FileNotFoundInStore
from lunar_api.services.library.service import LibraryService
from tests.database import Store


def make_case(store, seed="initial"):
    return store.save_html_document(seed + ".html", f"<p>{seed}</p>".encode())


def save(store, case, html):
    return store.update_html_document(
        case["id"], html, expected_version=store.get_html_document(case["id"])["html_version"]
    )


def pins(store):
    with closing(store._connect()) as db:
        return {row[0] for row in db.execute("SELECT file_id FROM library_files")}


def test_saves_keep_only_latest_html_and_leave_independent_pdf_intact(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("independent.pdf", "application/pdf", b"%PDF-1.4", retain=True)
    case = make_case(store)
    first = save(store, case, "<p>First edit</p>")
    latest = save(store, case, "<p>Latest edit</p>")
    expected = {pdf["id"], latest["html_file_id"]}
    assert pins(store) == expected
    assert {row["id"] for row in store.list_files()} == expected
    assert {path.name for path in store.files_dir.iterdir()} == expected
    assert first["html_file_id"] not in expected
    store.delete_html_document(case["id"])
    assert pins(store) == {pdf["id"]}
    assert {path.name for path in store.files_dir.iterdir()} == {pdf["id"]}


def test_a_different_uploaded_document_with_the_same_filename_is_untouched(tmp_path):
    store = Store(tmp_path)
    independent, _ = store.save_file(
        "initial.html", "text/html", b"<p>Distinct upload</p>", retain=True
    )
    case = make_case(store)
    save(store, case, "<p>Edited case</p>")
    assert independent["id"] in pins(store)
    assert store.file_path(independent["id"]).read_bytes() == b"<p>Distinct upload</p>"


def test_shared_old_html_is_reclaimed_only_after_all_reviews_move_to_new_content(tmp_path):
    store = Store(tmp_path)
    first = make_case(store)
    second = store.create_html_document(first["html_file_id"])
    old = first["html_file_id"]
    save(store, first, "<p>First case's edit</p>")
    assert store.file_path(old).exists() and old in pins(store)
    save(store, second, "<p>Second case's edit</p>")
    assert old not in pins(store)
    assert not (store.files_dir / old).exists()
    with pytest.raises(FileNotFoundInStore):
        store.get_file(old)


def test_independent_destination_pin_and_metadata_survive_reuse_by_multiple_reviews(tmp_path):
    store = Store(tmp_path)
    independent = store.save_html_document(
        "independent.html",
        b"<p>Independent resource</p>",
        library_metadata={"document_type": "law", "uploader_name": "Original uploader"},
    )
    store.rename_html_document(independent["id"], "Independent title")
    first, second = make_case(store, "first"), make_case(store, "second")
    save(store, first, "<p>Independent resource</p>")
    save(store, second, "<p>Independent resource</p>")
    save(store, second, "<p>Second moved away</p>")
    save(store, first, "<p>First moved away last</p>")
    assert independent["html_file_id"] in pins(store)
    row = store.get_html_document(independent["id"])
    assert row["display_name"] == "Independent title"
    assert row["document_type"] == "law" and row["uploader_name"] == "Original uploader"
    assert (
        store.file_path(independent["html_file_id"]).read_bytes() == b"<p>Independent resource</p>"
    )


def test_explicit_reupload_creates_an_independent_target_when_multiple_documents_share_bytes(
    tmp_path,
):
    store = Store(tmp_path)
    first = make_case(store)
    second = store.create_html_document(first["html_file_id"])
    old = first["html_file_id"]
    upload = store.save_html_document("explicit-reupload.html", b"<p>initial</p>")
    assert upload["id"] not in {first["id"], second["id"]}
    assert upload["html_file_id"] == old
    assert upload["html_filename"] == "explicit-reupload.html"
    assert store.get_html_document(first["id"])["html_filename"] == "initial.html"
    assert store.save_html_document("explicit-reupload.html", b"<p>initial</p>") == upload
    save(store, first, "<p>First updated</p>")
    save(store, second, "<p>Second updated</p>")
    assert old in pins(store) and store.file_path(old).exists()


def test_upload_does_not_take_the_name_of_an_unpublished_duplicate(tmp_path):
    store = Store(tmp_path)
    blob, _ = store.save_file("private.html", "text/html", b"<p>Duplicate</p>")
    document = store.save_html_document("public.htm", b"<p>Duplicate</p>")
    assert document["html_file_id"] == blob["id"]
    assert document["html_filename"] == "public.htm"
    assert store.get_file(blob["id"])["filename"] == "private.html"
    item = LibraryService(store).list()["items"][0]
    assert item["title"] == item["filename"] == "public.htm"


def test_standalone_alias_keeps_public_detail_download_and_reopen_pointing_to_latest(tmp_path):
    store = Store(tmp_path)
    library = LibraryService(store)
    original, _ = store.save_file("standalone.html", "text/html", b"<p>Source</p>")
    case = store.ensure_legacy_html_document(original["id"])
    latest = save(store, case, "<p>Latest</p>")
    assert latest["original_html_file_id"] is None
    assert not (store.files_dir / original["id"]).exists()
    old_identifier = "file:" + original["id"]
    detail = library.detail(old_identifier)
    assert detail["item"]["id"] == "html:" + case["id"]
    assert detail["content"] == "<p>Latest</p>"
    assert library.resolve(old_identifier)[1] == b"<p>Latest</p>"
    assert store.find_html_document_alias(original["id"]) == case["id"]
    assert library.list()["total"] == 1
    assert library.list(item_id=old_identifier)["total"] == 1
    store.delete_html_document(case["id"])
    assert pins(store) == set()
    with pytest.raises(ServiceError) as missing:
        library.detail(old_identifier)
    assert missing.value.status == 404


def test_reuploading_a_legacy_blob_never_reassigns_the_old_link(tmp_path):
    store = Store(tmp_path)
    library = LibraryService(store)
    original, _ = store.save_file("source.html", "text/html", b"<p>Source</p>")
    first = store.ensure_legacy_html_document(original["id"])
    save(store, first, "<p>First document latest</p>")
    second = store.save_html_document("uploaded-again.html", b"<p>Source</p>")
    assert second["id"] != first["id"]
    assert second["html_file_id"] == original["id"]
    alias = "file:" + original["id"]
    assert library.detail(alias)["content"] == "<p>First document latest</p>"
    store.delete_html_document(first["id"])
    with pytest.raises(ServiceError) as missing:
        library.detail(alias)
    assert missing.value.status == 404
    assert store.get_html_document_snapshot(second["id"])["html"] == "<p>Source</p>"


def test_active_pending_uploads_keep_their_bytes_and_lease_across_source_and_target_saves(tmp_path):
    store = Store(tmp_path)
    case = make_case(store)
    original = case["html_file_id"]
    store.save_file("pending-source.html", "text/html", b"<p>initial</p>")
    lease = store.get_file(original)["pending_upload_at"]
    target, _ = store.save_file("pending-target.html", "text/html", b"<p>Pending target</p>")
    target_lease = target["pending_upload_at"]
    save(store, case, "<p>Pending target</p>")
    assert store.get_file(original)["pending_upload_at"] == lease
    assert store.get_file(target["id"])["pending_upload_at"] == target_lease
    assert store.file_path(original).read_bytes() == b"<p>initial</p>"


def test_explicit_legacy_original_pruning_preserves_versions_and_is_idempotent(tmp_path):
    store = Store(tmp_path)
    original, _ = store.save_file("legacy.html", "text/html", b"<p>Original</p>")
    case = store.ensure_legacy_html_document(original["id"])
    latest = save(store, case, "<p>Latest</p>")
    # Recreate exactly the legacy retained-source shape without calling the
    # explicit-upload API, which intentionally creates an independent resource.
    with store._write_connection() as db:
        restored, _ = store._save_file(db, "legacy.html", "text/html", b"<p>Original</p>")
        store._retain_file(db, restored["id"])
        db.execute(
            "UPDATE html_documents SET original_html_file_id=? WHERE id=?",
            (original["id"], case["id"]),
        )
    result = store.prune_html_originals([case["id"]])
    assert result == {"removed_file_ids": [original["id"]], "removed_contents": 1}
    assert store.prune_html_originals([case["id"]]) == {
        "removed_file_ids": [],
        "removed_contents": 0,
    }
    current = store.get_html_document_snapshot(case["id"])
    assert current["html"] == latest["html"] and current["html_version"] == latest["html_version"]
    assert store.find_html_document_alias(original["id"]) == case["id"]
