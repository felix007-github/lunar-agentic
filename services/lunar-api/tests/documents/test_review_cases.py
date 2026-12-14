from __future__ import annotations

from tests.database import TestClient

PDF_BYTES = b"%PDF-1.4 fake pdf bytes"
HTML_BYTES = b"<html><body>hi</body></html>"


def _upload_documents(client: TestClient) -> tuple[str, str]:
    resp = client.post(
        "/api/files",
        files=[
            ("files", ("doc.pdf", PDF_BYTES, "application/pdf")),
            ("files", ("doc.html", HTML_BYTES, "text/html")),
        ],
    )
    files = resp.json()["files"]
    pdf_id = next(f["file_id"] for f in files if f["file_type"] == "application/pdf")
    html_id = next(f["file_id"] for f in files if f["file_type"] == "text/html")
    return pdf_id, html_id


def test_create_and_get(client: TestClient) -> None:
    _, html_id = _upload_documents(client)
    create = client.post("/api/html-documents", json={"html_file_id": html_id})
    assert create.status_code == 201
    rc = create.json()
    assert "pdf_file_id" not in rc
    assert rc["html_file_id"] == html_id
    assert rc["update_at"] == rc["created_at"]

    got = client.get(f"/api/html-documents/{rc['review_case_id']}")
    assert got.status_code == 200
    assert "pdf_file_id" not in got.json()
    assert got.json()["html_file_id"] == html_id
    assert got.json()["update_at"] == rc["update_at"]
    assert "pdf_filename" not in got.json()
    assert got.json()["html_filename"] == "doc.html"
    assert client.get(f"/api/review-cases/{rc['review_case_id']}").json() == got.json()


def test_list_html_documents(client: TestClient) -> None:
    _, html_id = _upload_documents(client)
    client.post("/api/review-cases", json={"html_file_id": html_id})

    resp = client.get("/api/html-documents", params={"page": 1, "size": 10})

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert "pdf_file_id" not in body["items"][0]
    assert body["items"][0]["html_file_id"] == html_id
    assert body["items"][0]["update_at"] == body["items"][0]["created_at"]
    assert "pdf_filename" not in body["items"][0]
    assert body["items"][0]["html_filename"] == "doc.html"


def test_update_html_document(client: TestClient) -> None:
    _, html_id = _upload_documents(client)
    created = client.post("/api/review-cases", json={"html_file_id": html_id}).json()
    review_case_id = created["review_case_id"]
    updated_html = "<html><body><p>edited</p></body></html>"

    resp = client.put(
        f"/api/html-documents/{review_case_id}/html",
        json={
            "html": updated_html,
            "expected_version": created["html_version"],
        },
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["review_case_id"] == review_case_id
    assert "pdf_file_id" not in body
    assert body["html_file_id"] != html_id
    assert body["html_filename"] == "doc.html"
    assert body["update_at"] != created["update_at"]
    assert client.get(f"/api/review-cases/{review_case_id}").json() == body

    download = client.get(f"/api/files/{body['html_file_id']}/download")
    assert download.status_code == 200
    assert download.text == updated_html


def test_create_unknown_file_404(client: TestClient) -> None:
    resp = client.post("/api/review-cases", json={"html_file_id": "nope"})
    assert resp.status_code == 404


def test_create_type_mismatch_400(client: TestClient) -> None:
    pdf_id, _ = _upload_documents(client)
    resp = client.post("/api/review-cases", json={"html_file_id": pdf_id})
    assert resp.status_code == 400


def test_create_rejects_the_legacy_pdf_association(client: TestClient) -> None:
    pdf_id, html_id = _upload_documents(client)
    response = client.post(
        "/api/review-cases", json={"pdf_file_id": pdf_id, "html_file_id": html_id}
    )
    assert response.status_code == 422
    assert client.get("/api/review-cases").json()["total"] == 0
    assert client.get(f"/api/files/{pdf_id}/download").content == PDF_BYTES
    assert client.get(f"/api/files/{html_id}/download").content == HTML_BYTES


def test_html_documents_with_shared_content_get_distinct_ids(client: TestClient) -> None:
    _, html_id = _upload_documents(client)
    body = {"html_file_id": html_id}
    first = client.post("/api/review-cases", json=body).json()
    second = client.post("/api/html-documents", json=body).json()
    assert first["review_case_id"] != second["review_case_id"]


def test_get_unknown_404(client: TestClient) -> None:
    assert client.get("/api/review-cases/nope").status_code == 404


def test_update_review_case_html_unknown_404(client: TestClient) -> None:
    resp = client.put(
        "/api/review-cases/nope/html",
        json={
            "html": "<html></html>",
            "expected_version": "0" * 32,
        },
    )
    assert resp.status_code == 404


def test_update_review_case_html_rejects_unclosed_script(client: TestClient) -> None:
    _, html_id = _upload_documents(client)
    created = client.post("/api/review-cases", json={"html_file_id": html_id}).json()

    resp = client.put(
        f"/api/review-cases/{created['review_case_id']}/html",
        json={
            "html": "<html><body><script>bad()<script></body></html>",
            "expected_version": created["html_version"],
        },
    )

    assert resp.status_code == 400
    assert "unclosed <script>" in resp.json()["detail"]


def test_update_review_case_html_removes_review_nav_ui_div(client: TestClient) -> None:
    _, html_id = _upload_documents(client)
    created = client.post("/api/review-cases", json={"html_file_id": html_id}).json()
    updated_html = (
        "<html><body><p>safe</p>"
        '<div data-conversion-critic-review-nav-ui="true" '
        'aria-label="Review highlight navigation"><button>Next</button></div>'
        "<p>after</p></body></html>"
    )

    resp = client.put(
        f"/api/review-cases/{created['review_case_id']}/html",
        json={
            "html": updated_html,
            "expected_version": created["html_version"],
        },
    )

    assert resp.status_code == 200
    body = resp.json()
    download = client.get(f"/api/files/{body['html_file_id']}/download")
    assert b"data-conversion-critic-review-nav-ui" not in download.content
    assert b"Review highlight navigation" not in download.content
    assert b"<p>safe</p>" in download.content
    assert b"<p>after</p>" in download.content


def test_update_review_case_html_removes_style_tags(client: TestClient) -> None:
    _, html_id = _upload_documents(client)
    created = client.post("/api/review-cases", json={"html_file_id": html_id}).json()
    updated_html = (
        "<html><head><style>body { color: black; }</style>"
        '<style data-conversion-critic-review="true">'
        "add { background: #c6efce; }"
        "</style></head><body><p>safe</p></body></html>"
    )

    resp = client.put(
        f"/api/review-cases/{created['review_case_id']}/html",
        json={
            "html": updated_html,
            "expected_version": created["html_version"],
        },
    )

    assert resp.status_code == 200
    body = resp.json()
    download = client.get(f"/api/files/{body['html_file_id']}/download")
    assert b"<style" not in download.content.lower()
    assert b"body { color: black; }" not in download.content
    assert b"data-conversion-critic-review" not in download.content
    assert b"#c6efce" not in download.content
    assert b"<p>safe</p>" in download.content


def test_delete_html_document_removes_only_unreferenced_html(client: TestClient) -> None:
    pdf_id, html_id = _upload_documents(client)
    created = client.post("/api/review-cases", json={"html_file_id": html_id}).json()

    resp = client.delete(f"/api/html-documents/{created['review_case_id']}")

    assert resp.status_code == 204
    assert client.get(f"/api/review-cases/{created['review_case_id']}").status_code == 404
    assert client.get(f"/api/files/{pdf_id}/download").status_code == 200
    assert client.get(f"/api/files/{html_id}/download").status_code == 404


def test_delete_review_case_keeps_shared_files(client: TestClient) -> None:
    pdf_id, html_id = _upload_documents(client)
    first = client.post("/api/review-cases", json={"html_file_id": html_id}).json()
    second = client.post("/api/review-cases", json={"html_file_id": html_id}).json()

    resp = client.delete(f"/api/review-cases/{first['review_case_id']}")

    assert resp.status_code == 204
    assert client.get(f"/api/review-cases/{first['review_case_id']}").status_code == 404
    assert client.get(f"/api/review-cases/{second['review_case_id']}").status_code == 200
    assert client.get(f"/api/files/{pdf_id}/download").status_code == 200
    assert client.get(f"/api/files/{html_id}/download").status_code == 200


def test_delete_review_case_unknown_404(client: TestClient) -> None:
    assert client.delete("/api/review-cases/nope").status_code == 404
