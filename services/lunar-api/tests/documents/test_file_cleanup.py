from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from lunar_api.repositories.documents.store import DocumentSaveConflict, FileNotFoundInStore
from tests.database import Store, TestClient
from tests.document_cleanup_command import document_cleanup as cleanup_files

PDF = b"%PDF-1.4 cleanup test"
HTML = "<html><body>version zero</body></html>"
OLD = (datetime.now(UTC) - timedelta(days=3)).isoformat()


def make_case(store: Store) -> tuple[str, str]:
    html, _ = store.save_file("test.html", "text/html", HTML.encode())
    case = store.create_html_document(html["id"])
    return case["id"], html["id"]


def backdate(store: Store, file_id: str, *, pending: str | None = None) -> None:
    with closing(store._connect()) as conn, conn:
        conn.execute(
            "UPDATE files SET created_at = ?, pending_upload_at = ? WHERE id = ?",
            (OLD, pending, file_id),
        )


def test_http_save_twice_then_delete_reclaims_all_versions(client: TestClient) -> None:
    store = client.app.state.documents.store
    pdf, _ = store.save_file("test.pdf", "application/pdf", PDF)
    case_id, original_id = make_case(store)
    versions = [original_id]
    for text in ("first update", "second update"):
        response = client.put(
            f"/api/review-cases/{case_id}/html",
            json={
                "html": f"<p>{text}</p>",
                "expected_version": store.get_html_document(case_id)["html_version"],
            },
        )
        assert response.status_code == 200
        versions.append(response.json()["html_file_id"])
        assert client.get(f"/api/files/{versions[-2]}/download").status_code == 404
        assert not (store.files_dir / versions[-2]).exists()
    assert client.delete(f"/api/review-cases/{case_id}").status_code == 204
    for file_id in versions:
        assert client.get(f"/api/files/{file_id}/download").status_code == 404
    assert store.file_path(pdf["id"]).read_bytes() == PDF
    assert {path.name for path in store.files_dir.iterdir()} == {pdf["id"]}
    with closing(store._connect()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1


def test_shared_versions_survive_until_the_last_reference_is_released(tmp_path: Path) -> None:
    store = Store(tmp_path)
    first_id, original_id = make_case(store)
    second_id = store.create_html_document(original_id)["id"]
    latest = store.update_html_document(
        first_id,
        "<p>shared replacement</p>",
        expected_version=store.get_html_document(first_id)["html_version"],
    )
    assert store.file_path(original_id).is_file()
    same_latest = store.update_html_document(
        second_id,
        "<p>shared replacement</p>",
        expected_version=store.get_html_document(second_id)["html_version"],
    )
    assert same_latest["html_file_id"] == latest["html_file_id"]
    with pytest.raises(FileNotFoundInStore):
        store.get_file(original_id)
    store.delete_html_document(first_id)
    assert store.file_path(latest["html_file_id"]).is_file()
    store.delete_html_document(second_id)
    assert list(store.files_dir.iterdir()) == []


def test_identical_save_and_invalid_update_preserve_current_content(tmp_path: Path) -> None:
    store = Store(tmp_path)
    case_id, original_id = make_case(store)
    assert (
        store.update_html_document(
            case_id, HTML, expected_version=store.get_html_document(case_id)["html_version"]
        )["html_file_id"]
        == original_id
    )
    with pytest.raises(ValueError, match="unclosed"):
        store.update_html_document(
            case_id,
            "<script>invalid",
            expected_version=store.get_html_document(case_id)["html_version"],
        )
    assert store.get_html_document(case_id)["html_file_id"] == original_id
    assert store.file_path(original_id).read_text() == HTML
    assert len(list(store.files_dir.iterdir())) == 1


def test_concurrent_saves_leave_only_the_current_version(tmp_path: Path) -> None:
    store = Store(tmp_path)
    case_id, _ = make_case(store)
    baseline = store.get_html_document(case_id)["html_version"]

    def save(number):
        try:
            store.update_html_document(
                case_id, f"<p>update {number}</p>", expected_version=baseline
            )
            return True
        except DocumentSaveConflict:
            return False

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(save, range(12)))
    assert results.count(True) == 1
    assert results.count(False) == 11
    latest_id = store.get_html_document(case_id)["html_file_id"]
    assert {path.name for path in store.files_dir.iterdir()} == {latest_id}
    with closing(store._connect()) as conn:
        assert {row["id"] for row in conn.execute("SELECT id FROM files")} == {latest_id}


def test_recent_reupload_is_available_for_a_new_case(tmp_path: Path) -> None:
    store = Store(tmp_path)
    case_id, original_id = make_case(store)
    backdate(store, original_id)
    store.save_file("again.html", "text/html", HTML.encode())
    store.update_html_document(
        case_id,
        "<p>replacement</p>",
        expected_version=store.get_html_document(case_id)["html_version"],
    )
    assert store.file_path(original_id).is_file()
    second_id = store.create_html_document(original_id)["id"]
    store.delete_html_document(second_id)
    with pytest.raises(FileNotFoundInStore):
        store.get_file(original_id)


def test_reupload_between_commit_and_unlink_keeps_its_content(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path)
    case_id, original_id = make_case(store)
    remove_contents = store._remove_file_contents

    def reupload_then_remove(file_ids: list[str]) -> list[str]:
        store.save_file("reuploaded.html", "text/html", HTML.encode())
        return remove_contents(file_ids)

    monkeypatch.setattr(store, "_remove_file_contents", reupload_then_remove)
    store.update_html_document(
        case_id,
        "<p>replacement</p>",
        expected_version=store.get_html_document(case_id)["html_version"],
    )
    assert store.file_path(original_id).read_text() == HTML


def test_historical_cleanup_previews_then_removes_only_expired_orphans(tmp_path: Path) -> None:
    store = Store(tmp_path)
    _, active_id = make_case(store)
    pdf, _ = store.save_file("retained.pdf", "application/pdf", PDF, retain=True)
    backdate(store, pdf["id"])
    backdate(store, active_id)
    old, _ = store.save_file("historical.html", "text/html", b"<p>unreferenced history</p>")
    backdate(store, old["id"])
    fresh, _ = store.save_file("fresh.html", "text/html", b"<p>new upload</p>")
    reupload, _ = store.save_file("reupload.html", "text/html", b"<p>upload again</p>")
    backdate(store, reupload["id"])
    store.save_file("reupload.html", "text/html", b"<p>upload again</p>")
    disk_only_id = hashlib.sha256(b"abandoned physical write").hexdigest()
    disk_only = store.files_dir / disk_only_id
    disk_only.write_bytes(b"abandoned physical write")
    old_time = datetime.fromisoformat(OLD).timestamp()
    os.utime(disk_only, (old_time, old_time))
    unrelated = store.files_dir / "do-not-remove.txt"
    unrelated.write_text("not a managed file")
    os.utime(unrelated, (old_time, old_time))
    fresh_disk = store.files_dir / hashlib.sha256(b"fresh physical write").hexdigest()
    fresh_disk.write_bytes(b"fresh physical write")

    preview = store.cleanup_unreferenced_files()
    assert preview["dry_run"] is True
    assert {item["file_id"] for item in preview["candidates"]} == {old["id"], disk_only_id}
    assert store.file_path(old["id"]).exists()
    assert disk_only.exists()
    applied = store.cleanup_unreferenced_files(dry_run=False)
    assert applied["removed_contents"] == 2
    assert not (store.files_dir / old["id"]).exists()
    assert not disk_only.exists()
    with pytest.raises(FileNotFoundInStore):
        store.get_file(old["id"])
    for file_id in (pdf["id"], active_id, fresh["id"], reupload["id"]):
        assert store.file_path(file_id).exists()
    assert unrelated.exists()
    assert fresh_disk.exists()


def test_unlink_failure_revokes_url_and_allows_later_disk_cleanup(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = client.app.state.documents.store
    case_id, original_id = make_case(store)
    original_path = store.files_dir / original_id
    unlink = Path.unlink

    def fail_old_content(path: Path, *args, **kwargs) -> None:
        if path == original_path:
            raise PermissionError("simulated file lock")
        unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_old_content)
        response = client.put(
            f"/api/review-cases/{case_id}/html",
            json={
                "html": "<p>new</p>",
                "expected_version": store.get_html_document(case_id)["html_version"],
            },
        )
        assert response.status_code == 200
    assert client.get(f"/api/files/{original_id}/download").status_code == 404
    assert original_path.exists()
    old_time = datetime.fromisoformat(OLD).timestamp()
    os.utime(original_path, (old_time, old_time))
    assert store.cleanup_unreferenced_files(dry_run=False)["removed_contents"] == 1
    assert not original_path.exists()


def test_unknown_case_update_does_not_create_an_orphan(tmp_path: Path) -> None:
    store = Store(tmp_path)
    with pytest.raises(KeyError):
        store.update_html_document(
            "missing-case", "<p>must not be written</p>", expected_version="0" * 32
        )
    assert list(store.files_dir.iterdir()) == []


def test_cleanup_cli_without_postgres_preserves_legacy_files(
    tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        cleanup_files.config,
        "Settings",
        lambda: SimpleNamespace(database_url=None, paths={"documents": tmp_path}),
    )
    store = Store(tmp_path)
    old, _ = store.save_file("old.html", "text/html", b"<p>old orphan</p>")
    backdate(store, old["id"])
    before = store.get_file(old["id"])
    for arguments in (["--data-dir", str(tmp_path)], ["--data-dir", str(tmp_path), "--apply"]):
        with pytest.raises(SystemExit) as error:
            cleanup_files.main(arguments)
        assert error.value.code == 2
        assert "DATABASE_URL is required" in capsys.readouterr().err
        assert store.file_path(old["id"]).read_bytes() == b"<p>old orphan</p>"
        assert store.get_file(old["id"]) == before
