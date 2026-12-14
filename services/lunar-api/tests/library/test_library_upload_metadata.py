"""Data Bank upload metadata is validated and attributed by the authenticated server."""

import pytest

from tests.library.test_data_bank_isolation import environment as authenticated_environment
from tests.library.test_library import environment as environment
from tests.library.test_library import upload

__all__ = ["authenticated_environment"]


@pytest.mark.parametrize("document_type", [None, "", "html", "PDF", "法律法规", "unknown"])
def test_invalid_or_missing_document_type_writes_nothing(environment, document_type):
    client, app = environment
    form = {} if document_type is None else {"document_type": document_type}
    response = client.post(
        "/api/library/files",
        data=form,
        files=[("files", ("source.html", b"<p>Do not save invalid uploads</p>", "text/html"))],
    )
    assert response.status_code == 422, response.text
    assert app.state.documents.store.list_files() == []
    assert app.state.documents.store.list_html_documents() == ([], 0)
    assert client.get("/api/library").json()["total"] == 0


@pytest.mark.parametrize(
    "document_type", ["law", "case", "contract", "report", "business", "other"]
)
def test_selected_document_type_is_persisted_independently_of_file_type(environment, document_type):
    client, _app = environment
    result = upload(
        client, [("content.html", b"<p>Document type selection</p>", "text/html")], document_type
    )
    item = result["items"][0]
    assert item["fileType"] == "text/html"
    assert item["documentType"] == document_type
    assert item["uploaderName"] == "原始文档"  # This isolated factory has no public auth layer.
    detail = client.get("/api/library/items/" + item["id"]).json()["item"]
    assert detail["documentType"] == document_type
    assert client.get("/api/library").json()["items"] == [detail]


@pytest.mark.parametrize("include_pdf", (False, True), ids=("html-only", "with-independent-pdf"))
def test_original_file_metadata_is_initialized_when_syncing_html(environment, include_pdf):
    client, app = environment
    store = app.state.documents.store
    html, _ = store.save_file("legacy.html", "text/html", b"<p>Legacy source</p>")
    assert client.get("/api/library", params={"q": html["id"]}).json()["items"] == []
    identifiers = []
    if include_pdf:
        pdf, _ = store.save_file("legacy.pdf", "application/pdf", b"%PDF-1.4 legacy")
        identifiers.append("file:" + pdf["id"])
    for identifier in identifiers:
        response = client.get("/api/library/items/" + identifier)
        assert response.status_code == 200, response.text
        item = response.json()["item"]
        assert item["uploaderName"] == "原始文档" and item["documentType"] is None
        assert item["intakeSource"] is None
    assert client.post("/api/library/import").status_code == 200
    (document,), _ = store.list_html_documents()
    assert document["uploader_name"] is None
    identifiers.append("html:" + document["id"])
    for identifier in identifiers:
        response = client.get("/api/library/items/" + identifier)
        assert response.json()["item"]["intakeSource"] == "existing_sync"


def test_session_assigns_the_uploader_and_client_fields_cannot_spoof_identity(
    authenticated_environment,
):
    app, client, (owner, member) = authenticated_environment
    actor = client.get("/api/auth/me", headers=owner).json()["user"]
    stranger = client.get("/api/auth/me", headers=member).json()["user"]
    response = client.post(
        "/api/library/files",
        headers=owner,
        data={
            "document_type": "contract",
            "uploaderName": "Forged name",
            "uploader_name": "Forged name",
            "uploader_id": stranger["id"],
            "intakeSource": "search_import",
            "intake_source": "existing_sync",
        },
        files=[("files", ("contract.html", b"<p>Private contract</p>", "text/html"))],
    )
    assert response.status_code == 201, response.text
    item = response.json()["items"][0]
    assert item["uploaderName"] == (actor["displayName"] or actor["username"])
    assert item["documentType"] == "contract"
    assert item["intakeSource"] == "manual_upload"
    store = app.state.tenants._applications[actor["id"]].state.documents.store
    stored = store.list_files()[0]
    assert stored["uploader_id"] == actor["id"]
    assert stored["uploader_name"] == item["uploaderName"]
    route = "/api/library/items/" + item["id"]
    shared = client.get(route, headers=member)
    assert shared.status_code == 200
    assert shared.json()["item"]["uploaderName"] == item["uploaderName"]
    assert shared.json()["item"]["canRename"] is False
    detail = client.get(route, headers=owner).json()["item"]
    assert detail.pop("htmlDocumentId") == store.list_html_documents()[0][0]["id"]
    assert detail == item


def test_pdf_and_html_receive_batch_metadata_and_duplicate_upload_preserves_it(
    authenticated_environment,
):
    _app, client, (owner, member) = authenticated_environment
    files = [
        ("files", ("source.pdf", b"%PDF-1.4 independent metadata", "application/pdf")),
        ("files", ("source.html", b"<p>Independent metadata</p>", "text/html")),
    ]
    first = client.post(
        "/api/library/files", data={"document_type": "law"}, files=files, headers=owner
    )
    assert first.status_code == 201, first.text
    items = first.json()["items"]
    actor = client.get("/api/auth/me", headers=owner).json()["user"]
    assert {item["fileType"] for item in items} == {"application/pdf", "text/html"}
    assert len(items) == 2
    for item in items:
        assert item["documentType"] == "law"
        assert item["uploaderName"] == (actor["displayName"] or actor["username"])
        assert "reviewCaseId" not in item and "files" not in item
        detail = client.get("/api/library/items/" + item["id"], headers=owner).json()["item"]
        if item["fileType"] == "text/html":
            assert detail.pop("htmlDocumentId")
        assert detail == item
    repeated = client.post(
        "/api/library/files", data={"document_type": "other"}, files=files, headers=owner
    )
    assert repeated.status_code == 201, repeated.text
    assert "reviewCaseId" not in first.json() and "reviewCaseId" not in repeated.json()
    assert repeated.json()["items"] == items
    other = client.post(
        "/api/library/files", data={"document_type": "business"}, files=files, headers=member
    )
    assert other.status_code == 201, other.text
    member_actor = client.get("/api/auth/me", headers=member).json()["user"]
    other_items = other.json()["items"]
    assert len(other_items) == 2
    assert {item["documentType"] for item in other_items} == {"business"}
    assert {item["uploaderName"] for item in other_items} == {
        member_actor["displayName"] or member_actor["username"]
    }
    assert {item["id"] for item in other_items}.isdisjoint(item["id"] for item in items)
    other_html = next(item for item in other_items if item["fileType"] == "text/html")
    shared = client.get("/api/library/items/" + other_html["id"], headers=owner)
    assert shared.status_code == 200
    assert shared.json()["item"]["canRename"] is True
    assert shared.json()["item"]["canOpenPrivateWorkspace"] is False
    assert client.get("/api/library", headers=member).json()["total"] == 4


def test_different_uploads_reusing_the_same_pdf_keep_per_file_document_types(
    authenticated_environment,
):
    _app, client, (owner, _member) = authenticated_environment
    batches = []
    for document_type in ("law", "report"):
        response = client.post(
            "/api/library/files",
            data={"document_type": document_type},
            files=[
                ("files", ("shared.pdf", b"%PDF-1.4 shared source", "application/pdf")),
                (
                    "files",
                    (document_type + ".html", f"<p>{document_type}</p>".encode(), "text/html"),
                ),
            ],
            headers=owner,
        )
        assert response.status_code == 201, response.text
        batches.append({item["fileType"]: item for item in response.json()["items"]})
    first, second = batches
    assert first["application/pdf"] == second["application/pdf"]
    assert first["application/pdf"]["documentType"] == "law"
    assert first["text/html"]["id"] != second["text/html"]["id"]
    current = client.get("/api/library", headers=owner).json()
    assert current["total"] == 3
    assert {item["id"]: item["documentType"] for item in current["items"]} == {
        first["application/pdf"]["id"]: "law",
        first["text/html"]["id"]: "law",
        second["text/html"]["id"]: "report",
    }
