from __future__ import annotations

from tests.database import TestClient

PDF_BYTES = b"%PDF-1.4 fake pdf bytes"
HTML_BYTES = b"<html><body>hi</body></html>"


def _upload(client: TestClient, *files: tuple[str, bytes, str]):
    return client.post(
        "/api/files",
        files=[("files", (name, data, ctype)) for name, data, ctype in files],
    )


def test_health(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_upload_pdf_and_html(client: TestClient) -> None:
    resp = _upload(
        client,
        ("doc.pdf", PDF_BYTES, "application/pdf"),
        ("doc.html", HTML_BYTES, "text/html"),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["files"]) == 2
    assert body["skipped"] == []
    kinds = {f["content_type"] for f in body["files"]}
    assert kinds == {"application/pdf", "text/html"}
    assert all(len(f["file_id"]) == 64 for f in body["files"])  # sha256 hex


def test_upload_html_removes_script_tags(client: TestClient) -> None:
    html = (
        b"<html><head><script>alert(1)</script></head>"
        b"<body><p>safe</p>"
        b'<script data-conversion-critic-review-nav="true">nav()</script>'
    )

    uploaded = _upload(client, ("doc.html", html, "text/html")).json()["files"][0]
    downloaded = client.get(f"/api/files/{uploaded['file_id']}/download")

    assert downloaded.status_code == 200
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert "script-src 'none'" in downloaded.headers["content-security-policy"]
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert b"<script" not in downloaded.content.lower()
    assert b"alert(1)" not in downloaded.content
    assert b"nav()" not in downloaded.content
    assert b"<p>safe</p>" in downloaded.content


def test_pdf_download_stays_inline_without_html_sandbox(client: TestClient) -> None:
    uploaded = _upload(client, ("doc.pdf", PDF_BYTES, "application/pdf")).json()["files"][0]
    downloaded = client.get(f"/api/files/{uploaded['file_id']}/download")

    assert downloaded.status_code == 200
    assert downloaded.headers["content-disposition"].startswith("inline;")
    assert "content-security-policy" not in downloaded.headers
    assert downloaded.headers["x-content-type-options"] == "nosniff"


def test_upload_html_rejects_unclosed_script(client: TestClient) -> None:
    html = b'<html><body><p>safe</p><script data-conversion-critic-review-nav="true">bad()<script>'

    body = _upload(client, ("doc.html", html, "text/html")).json()

    assert body["files"] == []
    assert body["skipped"][0]["filename"] == "doc.html"
    assert "unclosed <script>" in body["skipped"][0]["reason"]


def test_upload_html_removes_review_nav_ui_div(client: TestClient) -> None:
    html = (
        b"<html><body><p>safe</p>"
        b'<div data-conversion-critic-review-nav-ui="true" '
        b'aria-label="Review highlight navigation" style="position: fixed;">'
        b"<span>Highlights 0/7</span>"
        b'<select><option value="">Jump to highlight</option></select>'
        b'<button type="button">Prev</button>'
        b'<button type="button">Next</button>'
        b"</div>"
        b"<p>after</p></body></html>"
    )

    uploaded = _upload(client, ("doc.html", html, "text/html")).json()["files"][0]
    downloaded = client.get(f"/api/files/{uploaded['file_id']}/download")

    assert downloaded.status_code == 200
    assert b"data-conversion-critic-review-nav-ui" not in downloaded.content
    assert b"Review highlight navigation" not in downloaded.content
    assert b"Highlights 0/7" not in downloaded.content
    assert b"Jump to highlight" not in downloaded.content
    assert b"<p>safe</p>" in downloaded.content
    assert b"<p>after</p>" in downloaded.content


def test_upload_html_removes_style_tags(client: TestClient) -> None:
    html = (
        b"<html><head>"
        b"<style>body { color: black; }</style>"
        b'<style data-conversion-critic-review="true">'
        b"add, add * { background: #c6efce !important; }"
        b"del, del * { background: #ffc7ce !important; }"
        b"</style>"
        b'<style data-conversion-critic-review="true">add { color: #000; }</style>'
        b"</head><body><p>safe</p></body></html>"
    )

    uploaded = _upload(client, ("doc.html", html, "text/html")).json()["files"][0]
    downloaded = client.get(f"/api/files/{uploaded['file_id']}/download")

    assert downloaded.status_code == 200
    assert b"<style" not in downloaded.content.lower()
    assert b"data-conversion-critic-review" not in downloaded.content
    assert b"#c6efce" not in downloaded.content
    assert b"#ffc7ce" not in downloaded.content
    assert b"body { color: black; }" not in downloaded.content
    assert b"<p>safe</p>" in downloaded.content


def test_upload_html_rejects_unclosed_style_tag(client: TestClient) -> None:
    html = b'<html><head><style data-conversion-critic-review="true">add { color: #000; }</head>'

    body = _upload(client, ("doc.html", html, "text/html")).json()

    assert body["files"] == []
    assert body["skipped"][0]["filename"] == "doc.html"
    assert "unclosed <style>" in body["skipped"][0]["reason"]


def test_upload_html_rejects_unclosed_review_nav_ui_div(client: TestClient) -> None:
    html = b'<html><body><p>safe</p><div data-conversion-critic-review-nav-ui="true">bad'

    body = _upload(client, ("doc.html", html, "text/html")).json()

    assert body["files"] == []
    assert body["skipped"][0]["filename"] == "doc.html"
    assert "unclosed review navigation <div>" in body["skipped"][0]["reason"]


def test_upload_skips_unsupported(client: TestClient) -> None:
    resp = _upload(
        client,
        ("notes.txt", b"nope", "text/plain"),
        ("doc.pdf", PDF_BYTES, "application/pdf"),
    )
    body = resp.json()
    assert len(body["files"]) == 1
    assert len(body["skipped"]) == 1
    assert body["skipped"][0]["filename"] == "notes.txt"


def test_upload_dedup_same_content(client: TestClient) -> None:
    first = _upload(client, ("a.pdf", PDF_BYTES, "application/pdf")).json()
    second = _upload(client, ("b.pdf", PDF_BYTES, "application/pdf")).json()
    fid1 = first["files"][0]["file_id"]
    second_file = second["files"][0]
    assert second_file["file_id"] == fid1  # same content → same id
    assert second_file["deduplicated"] is True
    assert second_file["filename"] == "a.pdf"  # first filename wins


def test_download_inline(client: TestClient) -> None:
    fid = _upload(client, ("doc.pdf", PDF_BYTES, "application/pdf")).json()["files"][0]["file_id"]
    resp = client.get(f"/api/files/{fid}/download")
    assert resp.status_code == 200
    assert resp.content == PDF_BYTES
    assert resp.headers["content-type"].startswith("application/pdf")
    assert "inline" in resp.headers["content-disposition"]


def test_download_unknown_404(client: TestClient) -> None:
    assert client.get("/api/files/deadbeef/download").status_code == 404
