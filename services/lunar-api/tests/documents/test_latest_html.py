"""A review owns its latest HTML, while independent resources keep their own pin."""

from contextlib import closing

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.store import FileNotFoundInStore
from lunar_api.services.library.service import LibraryService
from tests.database import Store


def make_case(store, seed="initial"):
    pdf, _ = store.save_file(
        seed + ".pdf", "application/pdf", b"%PDF-1.4 " + seed.encode(), retain=True
    )
    html, _ = store.save_file(seed + ".html", "text/html", f"<p>{seed}</p>".encode(), retain=True)
    return store.create_review_case(pdf["id"], html["id"])


def save(store, case, html):
    return store.update_review_case_html(
        case["id"], html, expected_version=store.get_review_case(case["id"])["html_version"]
    )


def pins(store):
    with closing(store._connect()) as db:
        return {row[0] for row in db.execute("SELECT file_id FROM library_files")}


def test_pair_saves_keep_only_pdf_and_latest_html_in_metadata_and_on_disk(tmp_path):
    store = Store(tmp_path)
    case = make_case(store)
    first = save(store, case, "<p>First edit</p>")
    latest = save(store, case, "<p>Latest edit</p>")
    expected = {case["pdf_file_id"], latest["html_file_id"]}
    assert pins(store) == expected
    assert {row["id"] for row in store.list_files()} == expected
    assert {path.name for path in store.files_dir.iterdir()} == expected
    assert first["html_file_id"] not in expected
    store.delete_review_case(case["id"], retain_files=True)
    assert pins(store) == expected
    assert {path.name for path in store.files_dir.iterdir()} == expected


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
    pdf, _ = store.save_file("second.pdf", "application/pdf", b"%PDF-1.4 Second", retain=True)
    second = store.create_review_case(pdf["id"], first["html_file_id"])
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
    independent, _ = store.save_file(
        "independent.html",
        "text/html",
        b"<p>Independent resource</p>",
        retain=True,
        library_metadata={"document_type": "law", "uploader_name": "Original uploader"},
    )
    store.rename_library_file(independent["id"], "Independent title")
    first, second = make_case(store, "first"), make_case(store, "second")
    save(store, first, "<p>Independent resource</p>")
    save(store, second, "<p>Independent resource</p>")
    assert store.get_review_case(first["id"])["preserve_html_pin"] is True
    assert store.get_review_case(second["id"])["preserve_html_pin"] is True
    save(store, second, "<p>Second moved away</p>")
    save(store, first, "<p>First moved away last</p>")
    assert independent["id"] in pins(store)
    row = store.get_library_file(independent["id"])
    assert row["display_name"] == "Independent title"
    assert row["document_type"] == "law" and row["uploader_name"] == "Original uploader"
    assert store.file_path(independent["id"]).read_bytes() == b"<p>Independent resource</p>"


def test_explicit_reupload_protects_the_file_for_every_case_sharing_that_hash(tmp_path):
    store = Store(tmp_path)
    first = make_case(store)
    second = store.create_review_case(first["pdf_file_id"], first["html_file_id"])
    old = first["html_file_id"]
    store.save_file("explicit-reupload.html", "text/html", b"<p>initial</p>", retain=True)
    assert all(store.get_review_case(case["id"])["preserve_html_pin"] for case in (first, second))
    save(store, first, "<p>First updated</p>")
    save(store, second, "<p>Second updated</p>")
    assert old in pins(store) and store.file_path(old).exists()


def test_standalone_alias_keeps_public_detail_download_and_reopen_pointing_to_latest(tmp_path):
    store = Store(tmp_path)
    library = LibraryService(store)
    original, _ = store.save_file("standalone.html", "text/html", b"<p>Source</p>", retain=True)
    case = store.open_html_review(original["id"])
    latest = save(store, case, "<p>Latest</p>")
    assert latest["original_html_file_id"] is None
    assert not (store.files_dir / original["id"]).exists()
    old_identifier = "file:" + original["id"]
    detail = library.detail(old_identifier)
    assert detail["item"]["id"] == "review:" + case["id"]
    assert detail["content"] == "<p>Latest</p>"
    assert library.resolve(old_identifier)[1] == b"<p>Latest</p>"
    assert library.open_html_review(old_identifier)["reviewCaseId"] == case["id"]
    assert store.open_html_review(original["id"])["html_file_id"] == latest["html_file_id"]
    assert library.list()["total"] == 1
    assert library.list(item_id=old_identifier)["items"] == []
    store.delete_review_case(case["id"], retain_files=True)
    assert pins(store) == {latest["html_file_id"]}
    with pytest.raises(ServiceError) as missing:
        library.detail(old_identifier)
    assert missing.value.status == 404


def test_explicit_original_reupload_becomes_a_real_resource_instead_of_a_stale_alias(tmp_path):
    store = Store(tmp_path)
    library = LibraryService(store)
    original, _ = store.save_file("source.html", "text/html", b"<p>Source</p>", retain=True)
    first = store.open_html_review(original["id"])
    save(store, first, "<p>First document latest</p>")
    reuploaded, _ = store.save_file(
        "uploaded-again.html", "text/html", b"<p>Source</p>", retain=True
    )
    assert reuploaded["id"] == original["id"]
    assert store.missing_html_alias(original["id"]) is None
    assert library.detail("file:" + original["id"])["content"] == "<p>Source</p>"
    second = store.open_html_review(original["id"])
    assert second["id"] != first["id"]
    assert store.get_review_case_document(first["id"])["html"] == "<p>First document latest</p>"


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
    original, _ = store.save_file("legacy.html", "text/html", b"<p>Original</p>", retain=True)
    case = store.open_html_review(original["id"])
    latest = save(store, case, "<p>Latest</p>")
    # Recreate exactly the legacy retained-source shape without calling the
    # explicit-upload API, which intentionally creates an independent resource.
    with store._write_connection() as db:
        restored, _ = store._save_file(db, "legacy.html", "text/html", b"<p>Original</p>")
        store._retain_file(db, restored["id"])
        db.execute(
            "UPDATE review_cases SET original_html_file_id=? WHERE id=?",
            (original["id"], case["id"]),
        )
    result = store.prune_review_originals([case["id"]])
    assert result == {"removed_file_ids": [original["id"]], "removed_contents": 1}
    assert store.prune_review_originals([case["id"]]) == {
        "removed_file_ids": [],
        "removed_contents": 0,
    }
    current = store.get_review_case_document(case["id"])
    assert current["html"] == latest["html"] and current["html_version"] == latest["html_version"]
    assert store.open_html_review(original["id"])["id"] == case["id"]
