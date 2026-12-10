"""Data Bank upload metadata is validated and attributed by the authenticated server."""

import pytest

from tests.test_data_bank_isolation import environment as authenticated_environment
from tests.test_library import environment as environment
from tests.test_library import upload

__all__ = ["authenticated_environment"]


@pytest.mark.parametrize("document_type", [None, "", "html", "PDF", "法律法规", "unknown"])
def test_invalid_or_missing_document_type_writes_nothing(environment, document_type):
    client, app, _tools, _model = environment
    form = {} if document_type is None else {"document_type": document_type}
    response = client.post(
        "/api/library/files",
        data=form,
        files=[("files", ("source.html", b"<p>Do not save invalid uploads</p>", "text/html"))],
    )
    assert response.status_code == 422, response.text
    assert app.state.documents.store.list_files() == []
    assert app.state.documents.store.list_review_cases() == ([], 0)
    assert client.get("/api/library").json()["total"] == 0


@pytest.mark.parametrize(
    "document_type", ["law", "case", "contract", "report", "business", "other"]
)
def test_selected_content_type_is_persisted_independently_of_file_format(
    environment, document_type
):
    client, _app, _tools, _model = environment
    result = upload(
        client, [("content.html", b"<p>Content type selection</p>", "text/html")], document_type
    )
    item = result["items"][0]
    assert item["contentType"] == "text/html"
    assert item["documentType"] == document_type
    assert item["uploaderName"] == "原始文档"  # This isolated factory has no public auth layer.
    detail = client.get("/api/library/items/" + item["id"]).json()["item"]
    assert detail["documentType"] == document_type
    assert client.get("/api/library").json()["items"] == [detail]


def test_legacy_file_and_group_remain_original_and_unclassified(environment):
    client, app, _tools, _model = environment
    store = app.state.documents.store
    pdf, _ = store.save_file("legacy.pdf", "application/pdf", b"%PDF-1.4 legacy")
    html, _ = store.save_file("legacy.html", "text/html", b"<p>Legacy source</p>")
    review = store.create_review_case(pdf["id"], html["id"])
    identifiers = ["review:" + review["id"], "file:" + pdf["id"], "file:" + html["id"]]
    for identifier in identifiers:
        response = client.get("/api/library/items/" + identifier)
        assert response.status_code == 200, response.text
        item = response.json()["item"]
        assert item["uploaderName"] == "原始文档" and item["documentType"] is None
        assert item["intakeSource"] is None
    assert client.post("/api/library/import").status_code == 200
    assert store.get_review_case(review["id"])["uploader_name"] is None
    for identifier in identifiers:
        response = client.get("/api/library/items/" + identifier)
        assert response.json()["item"]["intakeSource"] == "existing_sync"


def test_session_assigns_the_uploader_and_client_fields_cannot_spoof_identity(
    authenticated_environment,
):
    app, client, _tools, (owner, member) = authenticated_environment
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
    assert client.get(route, headers=owner).json()["item"] == item


def test_paired_documents_share_metadata_and_duplicate_upload_preserves_it(
    authenticated_environment,
):
    _app, client, _tools, (owner, member) = authenticated_environment
    files = [
        ("files", ("source.pdf", b"%PDF-1.4 paired metadata", "application/pdf")),
        ("files", ("source.html", b"<p>Paired metadata</p>", "text/html")),
    ]
    first = client.post(
        "/api/library/files", data={"document_type": "law"}, files=files, headers=owner
    )
    assert first.status_code == 201, first.text
    group = first.json()["items"][0]
    actor = client.get("/api/auth/me", headers=owner).json()["user"]
    assert group["documentType"] == "law"
    assert group["uploaderName"] == (actor["displayName"] or actor["username"])
    assert "reviewCaseId" not in group
    assert len(first.json()["items"]) == 1 and len(group["files"]) == 2
    for variant in group["files"]:
        item = client.get("/api/library/items/" + variant["id"], headers=owner).json()["item"]
        assert item["documentType"] == "law" and item["uploaderName"] == group["uploaderName"]
    repeated = client.post(
        "/api/library/files", data={"document_type": "other"}, files=files, headers=owner
    )
    assert repeated.status_code == 201, repeated.text
    assert "reviewCaseId" not in first.json() and "reviewCaseId" not in repeated.json()
    assert repeated.json()["items"][0] == group
    other = client.post(
        "/api/library/files", data={"document_type": "business"}, files=files, headers=member
    )
    assert other.status_code == 201, other.text
    member_actor = client.get("/api/auth/me", headers=member).json()["user"]
    other_group = other.json()["items"][0]
    assert other_group["documentType"] == "business"
    assert other_group["uploaderName"] == (member_actor["displayName"] or member_actor["username"])
    assert other_group["id"] != group["id"]
    assert {variant["id"] for variant in other_group["files"]}.isdisjoint(
        variant["id"] for variant in group["files"]
    )
    shared = client.get("/api/library/items/" + other_group["id"], headers=owner)
    assert shared.status_code == 200
    assert shared.json()["item"]["canRename"] is True
    assert shared.json()["item"]["canOpenPrivateWorkspace"] is False
    assert client.get("/api/library", headers=member).json()["total"] == 2


def test_different_pairs_reusing_the_same_pdf_keep_their_own_content_types(
    authenticated_environment,
):
    _app, client, _tools, (owner, _member) = authenticated_environment
    groups = []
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
        groups.append(response.json()["items"][0])
    details = [
        client.get(f"/api/library/items/{group['id']}", headers=owner).json()["item"]
        for group in groups
    ]
    assert len({item["reviewCaseId"] for item in details}) == 2
    assert groups[0]["files"][0]["id"] == groups[1]["files"][0]["id"]
    current = client.get("/api/library", headers=owner).json()
    assert current["total"] == 2
    assert {item["id"]: item["documentType"] for item in current["items"]} == {
        group["id"]: group["documentType"] for group in groups
    }
