"""Data Bank shares resources while preserving ownership and private business records."""

import hashlib
import re
from contextlib import closing

import pytest

from lunar_api.app import create_app
from lunar_api.config import Settings
from lunar_api.services.auth.service import SESSION_COOKIE
from tests.database import TestClient, database_for
from tests.library.reference_fixtures import reference_id, seed_snapshots, stored_references

ORIGIN = "http://127.0.0.1:5100"
PASSWORD = "Data bank private test password 123!"
REFERENCE = {
    "id": "PUBLIC-DEMO-1",
    "title": "Imported reference",
    "jurisdiction": "New York",
    "year": 2026,
    "topic": "delivery",
    "synthetic": False,
    "text": "A shared source, imported into one user's private snapshot collection.",
}


def assert_public_item(item):
    assert re.fullmatch(r"[0-9a-f]{12}", item["id"])
    assert {"ownerId", "localId", "source", "files"}.isdisjoint(item)


@pytest.fixture
def environment(tmp_path):
    database = database_for(tmp_path / "database")
    settings = Settings(data_dir=tmp_path / "files", env_file=None, environ={})
    app = create_app(settings, overrides={"database": database})
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        identities = []
        for username in ("owner", "member"):
            client.cookies.clear()
            response = client.post(
                "/api/auth/register",
                json={"username": username, "password": PASSWORD},
                headers={"Origin": ORIGIN},
            )
            assert response.status_code == 201, response.text
            identities.append(
                {"Origin": ORIGIN, "Cookie": f"{SESSION_COOKIE}={client.cookies[SESSION_COOKIE]}"}
            )
        client.cookies.clear()
        yield app, client, identities


def seed_user_references(app, client, headers, username, rows):
    assert client.get("/api/library", headers=headers).status_code == 200
    identifier = app.state.auth.repository.by_username(username)["id"]
    library = app.state.tenants._applications[identifier].state.library
    seed_snapshots(library, rows, intake_source="search_import", modifier=username)


def html_detail(client, headers, item):
    detail = client.get(f"/api/library/items/{item['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    return detail.json()["item"]


def test_shared_pdf_opens_inline_only_for_an_authenticated_request(environment):
    _app, client, (owner, member) = environment
    pdf = b"%PDF-1.4\n%%EOF"
    uploaded = client.post(
        "/api/library/files",
        files=[
            ("files", ("source.pdf", pdf, "application/pdf")),
            ("files", ("source.html", b"<p>Source HTML</p>", "text/html")),
        ],
        data={"document_type": "law"},
        headers=owner,
    )
    assert uploaded.status_code == 201, uploaded.text
    items = {item["fileType"]: item for item in uploaded.json()["items"]}
    pdf_item, html_item = items["application/pdf"], items["text/html"]
    pdf_path = f"/api/library/items/{pdf_item['id']}/download"
    assert client.get(pdf_path, params={"inline": "true"}).status_code == 401

    navigation_headers = {"Cookie": member["Cookie"]}
    response = client.get(pdf_path, params={"inline": "true"}, headers=navigation_headers)
    assert response.status_code == 200
    assert response.content == pdf
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == "inline; filename*=UTF-8''source.pdf"
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"
    attachment = client.get(pdf_path, headers=navigation_headers)
    assert attachment.headers["content-disposition"] == "attachment; filename*=UTF-8''source.pdf"

    html = client.get(
        f"/api/library/items/{html_item['id']}/download",
        params={"inline": "true"},
        headers=navigation_headers,
    )
    assert html.status_code == 200
    assert html.headers["content-disposition"].startswith("attachment;")
    assert "script-src 'none'" in html.headers["content-security-policy"]


def test_shared_library_id_filter_requires_the_complete_visible_id(environment):
    app, client, (owner, member) = environment
    content = b"<p>Identically stored file</p>"
    uploads = []
    for user in (owner, member):
        response = client.post(
            "/api/library/files",
            files=[("files", ("same.html", content, "text/html"))],
            data={"document_type": "law"},
            headers=user,
        )
        assert response.status_code == 201, response.text
        uploads.append(response.json()["items"][0])

    owner_item, member_item = uploads
    assert owner_item["id"] != member_item["id"]
    for item in uploads:
        assert_public_item(item)
        assert "sourceId" not in item
        assert client.get(f"/api/library/items/{item['id']}/download", headers=member).content == (
            content
        )
        response = client.get(
            "/api/library",
            params={"id": item["id"], "size": 1, "document_type": "law"},
            headers=member,
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["total"] == 1 and result["counts"] == {"file": 1, "reference": 0}
        assert [match["id"] for match in result["items"]] == [item["id"]]
    owner_id = app.state.auth.repository.by_username("owner")["id"]
    local_id = f"file:{hashlib.sha256(content).hexdigest()}"
    for identifier in (owner_item["id"][:-1], local_id, f"shared:{owner_id}:{local_id}"):
        missing = client.get("/api/library", params={"id": identifier}, headers=owner)
        assert missing.status_code == 200 and missing.json()["total"] == 0
        assert client.get(f"/api/library/items/{identifier}", headers=owner).status_code == 404

    restarted = create_app(app.state.settings, overrides={"database": app.state.database})
    with TestClient(restarted, base_url="http://127.0.0.1:8000") as after_restart:
        result = after_restart.get("/api/library", headers=member)
        assert result.status_code == 200, result.text
        assert {item["id"] for item in result.json()["items"]} == {item["id"] for item in uploads}


def test_library_assets_are_shared_with_owner_or_admin_management(environment):
    app, client, (owner, member) = environment
    uploaded = client.post(
        "/api/library/files",
        files=[("files", ("owner-only.html", b"<p>Owner private material</p>", "text/html"))],
        data={"document_type": "business"},
        headers=owner,
    )
    assert uploaded.status_code == 201, uploaded.text
    file_item = uploaded.json()["items"][0]
    citation = client.post(
        "/api/citations/documents",
        files={
            "file": (
                "private-citation.html",
                b"<p>Private Example v. Sample, 123 Test 456 (2026).</p>",
                "text/html",
            )
        },
        headers=owner,
    )
    assert citation.status_code == 201, citation.text
    seed_user_references(app, client, owner, "owner", [REFERENCE])
    imported = client.post("/api/library/import", headers=owner)
    assert imported.status_code == 200, imported.text
    assert imported.json() == {"files": 0, "references": 0, "skippedSynthetic": 0, "warnings": []}
    owned = client.get("/api/library", params={"size": 100}, headers=owner)
    assert owned.status_code == 200, owned.text
    assert owned.json()["counts"] == {"file": 1, "reference": 1}
    assert client.get("/api/library", headers=member).json()["total"] == 2
    citation_id = citation.json()["id"]
    for identity in (owner, member):
        assert (
            client.get("/api/library", params={"source": "citation"}, headers=identity).status_code
            == 422
        )
        route = f"/api/library/items/citation:{citation_id}"
        assert client.get(route, headers=identity).status_code == 404
        assert client.get(route + "/download", headers=identity).status_code == 404
        assert client.delete(route, headers=identity).status_code == 404
    for suffix in ("", "/export"):
        route = f"/api/citations/documents/{citation_id}{suffix}"
        assert client.get(route, headers=owner).status_code == 200
        assert client.get(route, headers=member).status_code == 404

    for item in owned.json()["items"]:
        for suffix in ("", "/download"):
            assert (
                client.get(f"/api/library/items/{item['id']}{suffix}", headers=owner).status_code
                == 200
            )
            shared = client.get(f"/api/library/items/{item['id']}{suffix}", headers=member)
            assert shared.status_code == 200, (item["id"], suffix, shared.text)
            assert "no-store" in shared.headers["cache-control"]
        detail = client.get(f"/api/library/items/{item['id']}", headers=member).json()["item"]
        assert detail["canRename"] is False and detail["canDelete"] is False
        if item["canDelete"]:
            assert (
                client.delete(f"/api/library/items/{item['id']}", headers=member).status_code == 403
            )

    spoofed = client.get(
        "/api/library",
        params={"userId": "owner", "storagePrefix": app.state.database.schema_prefix},
        headers={**member, "X-Storage-Prefix": app.state.database.schema_prefix},
    )
    assert spoofed.json()["total"] == 2
    assert all(not row["canRename"] for row in spoofed.json()["items"])
    download = client.get(f"/api/library/items/{file_item['id']}/download", headers=owner)
    assert b"Owner private material" in download.content
    assert client.get("/api/library", headers=owner).json()["total"] == 2
    assert client.get("/api/library", headers=member).json()["total"] == 2
    member_upload = client.post(
        "/api/library/files",
        files=[("files", ("member-only.html", b"<p>Member private material</p>", "text/html"))],
        data={"document_type": "report"},
        headers=member,
    )
    assert member_upload.status_code == 201
    member_item = member_upload.json()["items"][0]
    for suffix in ("", "/download"):
        assert (
            client.get(f"/api/library/items/{member_item['id']}{suffix}", headers=owner).status_code
            == 200
        )
    assert client.get("/api/library", headers=owner).json()["total"] == 3
    assert client.get("/api/library", headers=member).json()["total"] == 3
    admin_item = client.get(f"/api/library/items/{member_item['id']}", headers=owner).json()["item"]
    assert admin_item["canRename"] is True and admin_item["canDelete"] is True
    assert (
        client.delete(f"/api/library/items/{member_item['id']}", headers=owner).status_code == 204
    )
    assert client.get("/api/library", headers=member).json()["total"] == 2


def test_equal_body_references_remain_independent_across_owners(environment):
    app, client, (owner, member) = environment
    original = [
        REFERENCE,
        REFERENCE
        | {
            "id": "PUBLIC-DEMO-2",
            "title": "Another regional source",
            "jurisdiction": "California",
            "year": 2021,
        },
    ]
    seed_user_references(app, client, owner, "owner", original)
    listing = client.get("/api/library", headers=owner).json()
    assert listing["total"] == 2 and listing["counts"] == {"file": 0, "reference": 2}
    owner_items = {item["sourceId"]: item["id"] for item in listing["items"]}
    for item in listing["items"]:
        assert_public_item(item)
        assert len(item["sources"]) == 1
        assert item["sources"][0]["sourceId"] == item["sourceId"]

    seed_user_references(app, client, member, "member", original)
    before = client.get("/api/library", headers=member).json()
    assert before["total"] == 4
    removed_id = owner_items[original[1]["id"]]
    removed_route = f"/api/library/items/{removed_id}"
    assert client.delete(removed_route, headers=member).status_code == 403
    assert client.delete(removed_route, headers=owner).status_code == 204
    assert client.get(removed_route, headers=member).status_code == 404
    remaining = client.get("/api/library", headers=owner).json()
    assert remaining["total"] == 3
    for item in remaining["items"]:
        route = f"/api/library/items/{item['id']}"
        response = client.get(route, headers=member)
        assert response.status_code == 200
        detail = response.json()
        assert detail["content"] == REFERENCE["text"]
        assert len(detail["item"]["sources"]) == 1
        assert detail["item"]["sourceId"] == item["sourceId"]
        assert client.get(route + "/download", headers=member).content == REFERENCE["text"].encode()
    assert {item["id"] for item in remaining["items"]} == {
        item["id"] for item in before["items"] if item["id"] != removed_id
    }


def test_hidden_legacy_demo_rows_do_not_receive_public_links(environment):
    app, client, (owner, member) = environment
    assert client.get("/api/library", headers=owner).status_code == 200
    identifier = app.state.auth.repository.by_username("owner")["id"]
    library = app.state.tenants._applications[identifier].state.library
    legacy = [
        dict(REFERENCE) | {"id": "LEGACY-SAMPLE-A", "synthetic": True},
        dict(REFERENCE) | {"id": "LEGACY-SAMPLE-B", "synthetic": True},
    ]
    seed_snapshots(library, legacy)
    synced = client.post("/api/library/import", headers=owner)
    assert synced.status_code == 200
    assert synced.json() == {
        "files": 0,
        "references": 0,
        "skippedSynthetic": 0,
        "warnings": [],
    }
    assert len(stored_references(library)) == 2
    for identity in (owner, member):
        listing = client.get("/api/library", headers=identity).json()
        assert listing["total"] == 0 and listing["counts"] == {"file": 0, "reference": 0}
    aliases = [reference_id(row["id"]) for row in legacy]
    for alias in aliases:
        route = f"/api/library/items/{alias}"
        for identity in (owner, member):
            for suffix in ("", "/download"):
                assert client.get(route + suffix, headers=identity).status_code == 404
            assert client.delete(route, headers=identity).status_code == 404
    assert client.post("/api/library/import", headers=owner).json()["references"] == 0
    assert len(stored_references(library)) == 2


def test_admin_saves_another_users_html_without_access_to_private_chat(environment):
    _app, client, (admin, uploader) = environment
    original = b"<p>Shared original</p>"
    editable = [("files", ("shared.html", original, "text/html"))]
    own_copy = client.post(
        "/api/library/files",
        files=editable,
        data={"document_type": "law"},
        headers=admin,
    )
    assert own_copy.status_code == 201, own_copy.text
    own_id = own_copy.json()["items"][0]["id"]
    uploaded = client.post(
        "/api/library/files",
        files=editable,
        data={"document_type": "law"},
        headers=uploader,
    )
    assert uploaded.status_code == 201, uploaded.text
    (html_file,) = uploaded.json()["items"]
    review_path = f"/api/library/items/{html_file['id']}"
    detail = client.get(review_path, headers=admin).json()["item"]
    assert detail["canEdit"] is True and detail["canOpenPrivateWorkspace"] is False
    assert {"requiresReview", "htmlDocumentId"}.isdisjoint(detail)
    owned_review = client.get(review_path, headers=uploader).json()["item"]
    assert_public_item(owned_review)
    document_id = owned_review["htmlDocumentId"]
    assert owned_review["canOpenPrivateWorkspace"] is True
    private_path = f"/api/html-documents/{document_id}"
    chat_path = f"{private_path}/chat-messages"
    saved_message = client.put(
        f"{chat_path}/message",
        json={"role": "user", "content": "Private notes", "status": "complete"},
        headers=uploader,
    )
    assert saved_message.status_code == 200, saved_message.text
    assert client.get(private_path, headers=admin).status_code == 404
    assert client.get(chat_path, headers=admin).status_code == 404
    assert (
        client.put(
            private_path + "/html",
            json={"html": "<p>Forbidden</p>", "expected_version": owned_review["htmlVersion"]},
            headers=admin,
        ).status_code
        == 404
    )

    edited = "<p>Administrator's edit</p>"
    assert (
        client.put(
            review_path + "/html",
            json={"html": edited, "expected_version": owned_review["htmlVersion"]},
            headers={"Origin": ORIGIN},
        ).status_code
        == 401
    )
    saved = client.put(
        review_path + "/html",
        json={"html": edited, "expected_version": owned_review["htmlVersion"]},
        headers=admin,
    )
    assert saved.status_code == 200, saved.text
    saved_item = saved.json()["item"]
    assert_public_item(saved_item)
    assert saved_item["id"] == html_file["id"]
    assert saved_item["canOpenPrivateWorkspace"] is False
    assert "htmlDocumentId" not in saved_item
    assert saved.json()["content"] == edited
    assert saved_item["htmlVersion"] != owned_review["htmlVersion"]
    readonly_save = client.put(
        review_path + "/html",
        json={"html": "<p>Stale owner draft</p>", "expected_version": owned_review["htmlVersion"]},
        headers=uploader,
    )
    assert readonly_save.status_code == 403, readonly_save.text
    current = client.get(review_path, headers=uploader).json()
    assert current["item"]["htmlVersion"] == saved_item["htmlVersion"]
    assert current["content"] == edited
    assert client.get(review_path + "/download", headers=uploader).content == edited.encode()
    assert client.get(f"/api/library/items/{own_id}/download", headers=admin).content == original
    assert client.get(chat_path, headers=uploader).json()["items"] == [saved_message.json()]


def test_last_modifier_follows_shared_and_private_writes_without_changing_uploader(environment):
    _app, client, (admin, member) = environment
    account = client.get("/api/auth/me", headers=member).json()["user"]
    granted = client.patch(
        f"/api/auth/users/{account['id']}", json={"documentPermission": "edit"}, headers=admin
    )
    assert granted.status_code == 200
    upload = client.post(
        "/api/library/files",
        files=[("files", ("modified.html", b"<p>Original member upload</p>", "text/html"))],
        data={"document_type": "law"},
        headers=member,
    )
    assert upload.status_code == 201, upload.text
    (original,) = upload.json()["items"]
    assert original["lastModifiedBy"] == "member"
    assert original["lastModifiedAt"] == original["createdAt"]
    path = f"/api/library/items/{original['id']}"
    rename = client.patch(path, json={"title": "After rename"}, headers=admin)
    assert rename.status_code == 200, rename.text
    renamed = rename.json()["item"]
    assert renamed["lastModifiedBy"] == "owner"
    assert renamed["lastModifiedAt"] > original["lastModifiedAt"]
    assert renamed["updatedAt"] == original["updatedAt"]

    unchanged_rename = client.patch(path, json={"title": "After rename"}, headers=member)
    assert unchanged_rename.json()["item"] == renamed | {"canOpenPrivateWorkspace": True}
    review_path = path
    review = client.get(review_path, headers=member).json()["item"]
    assert review["lastModifiedBy"] == renamed["lastModifiedBy"]
    assert review["lastModifiedAt"] == renamed["lastModifiedAt"]

    private_path = f"/api/html-documents/{review['htmlDocumentId']}"
    lease = {"lease_id": "a" * 32}
    acquired = client.post(private_path + "/edit-lease", json=lease, headers=member)
    assert acquired.status_code == 200 and acquired.json()["acquired"]
    conflict = client.put(
        review_path + "/html",
        json={"html": "<p>Blocked by owner lease</p>", "expected_version": review["htmlVersion"]},
        headers=admin,
    )
    assert conflict.status_code == 423
    unchanged_save = client.put(
        private_path + "/html",
        json={
            "html": "<p>Original member upload</p>",
            "expected_version": review["htmlVersion"],
            **lease,
        },
        headers=member,
    )
    assert unchanged_save.status_code == 200, unchanged_save.text
    unchanged_review = client.get(review_path, headers=admin).json()["item"]
    assert unchanged_review["lastModifiedBy"] == "owner"
    assert unchanged_review["lastModifiedAt"] == review["lastModifiedAt"]

    private_save = client.put(
        private_path + "/html",
        json={
            "html": "<p>Member edited privately</p>",
            "expected_version": unchanged_save.json()["html_version"],
            **lease,
        },
        headers=member,
    )
    assert private_save.status_code == 200, private_save.text
    assert (
        client.post(review_path + "/edit-lease/release", json=lease, headers=member).status_code
        == 204
    )
    private_item = client.get(review_path, headers=admin).json()["item"]
    assert private_item["lastModifiedBy"] == "member"
    shared_save = client.put(
        review_path + "/html",
        json={
            "html": "<p>Administrator edited</p>",
            "expected_version": private_item["htmlVersion"],
        },
        headers=admin,
    )
    assert shared_save.status_code == 200, shared_save.text
    saved = shared_save.json()["item"]
    assert saved["lastModifiedBy"] == "owner"
    assert saved["lastModifiedAt"] > private_item["lastModifiedAt"]
    assert saved["uploaderName"] == original["uploaderName"] == "member"
    (listed,) = client.get("/api/library", headers=admin).json()["items"]
    assert listed["lastModifiedBy"] == "owner"
    assert listed["lastModifiedAt"] == saved["lastModifiedAt"]

    deleted = client.delete(review_path, headers=member)
    assert deleted.status_code == 204
    assert client.get("/api/library", headers=member).json()["items"] == []


def test_deleting_reviewed_html_leaves_the_independent_pdf(environment):
    _app, client, (owner, member) = environment
    uploaded = client.post(
        "/api/library/files",
        files=[
            ("files", ("source.pdf", b"%PDF-1.4 data bank source", "application/pdf")),
            ("files", ("source.html", b"<p>Data Bank retained content</p>", "text/html")),
        ],
        data={"document_type": "law"},
        headers=owner,
    )
    assert uploaded.status_code == 201, uploaded.text
    value = uploaded.json()
    assert "reviewCaseId" not in value
    assert len(value["items"]) == 2
    by_type = {item["fileType"]: item for item in value["items"]}
    pdf, html = by_type["application/pdf"], by_type["text/html"]
    group = html_detail(client, owner, html)
    assert_public_item(group)
    case_id = group["htmlDocumentId"]
    assert group["canOpenPrivateWorkspace"] is True
    assert group["fileType"] == "text/html"
    assert group["canDelete"] is True
    assert client.get("/api/library", headers=owner).json()["counts"] == {
        "file": 2,
        "reference": 0,
    }
    shared = client.get("/api/library", headers=member).json()
    assert shared["total"] == 2
    assert {item["fileType"] for item in shared["items"]} == {"text/html", "application/pdf"}
    for item in shared["items"]:
        assert item["canOpenPrivateWorkspace"] is False and item["canEdit"] is False
        assert "htmlDocumentId" not in item and "files" not in item
    assert client.get(f"/api/html-documents/{case_id}", headers=member).status_code == 404
    assert (
        client.put(
            f"/api/library/items/{group['id']}/html",
            json={"html": "<p>Forbidden</p>", "expected_version": group["htmlVersion"]},
            headers=member,
        ).status_code
        == 403
    )
    for item in (group, pdf):
        path = f"/api/library/items/{item['id']}"
        assert client.delete(path, headers=member).status_code == 403
        for suffix in ("", "/download"):
            assert client.get(path + suffix, headers=owner).status_code == 200
            assert client.get(path + suffix, headers=member).status_code == 200
    assert client.delete(f"/api/library/reviews/{group['id']}", headers=owner).status_code == 404
    assert client.delete(f"/api/library/items/{group['id']}", headers=owner).status_code == 204
    assert client.get(f"/api/html-documents/{case_id}", headers=owner).status_code == 404
    assert client.get(f"/api/library/items/{group['id']}", headers=owner).status_code == 404
    standalone = client.get("/api/library", headers=owner).json()
    assert standalone["total"] == 1 and standalone["counts"] == {"file": 1, "reference": 0}
    assert [item["id"] for item in standalone["items"]] == [pdf["id"]]
    assert client.get("/api/library", headers=member).json()["total"] == 1
    pdf_path = f"/api/library/items/{pdf['id']}"
    assert (
        client.get(pdf_path + "/download", headers=member).content == b"%PDF-1.4 data bank source"
    )
    assert client.delete(pdf_path, headers=owner).status_code == 204
    assert client.get("/api/library", headers=owner).json()["total"] == 0


def test_admin_deletes_a_pdf_independently_of_owner_reviews(environment):
    _app, client, (admin, owner) = environment
    pdf_bytes = b"%PDF-1.4 same PDF uploaded by two accounts"
    pdf_upload = ("files", ("source.pdf", pdf_bytes, "application/pdf"))
    admin_upload = client.post(
        "/api/library/files", files=[pdf_upload], data={"document_type": "law"}, headers=admin
    )
    assert admin_upload.status_code == 201, admin_upload.text
    (admin_pdf,) = admin_upload.json()["items"]
    uploaded = client.post(
        "/api/library/files",
        files=[
            pdf_upload,
            ("files", ("first.html", b"<p>First review</p>", "text/html")),
            ("files", ("second.html", b"<p>Second review</p>", "text/html")),
        ],
        data={"document_type": "law"},
        headers=owner,
    )
    assert uploaded.status_code == 201, uploaded.text
    items = uploaded.json()["items"]
    pdf = next(item for item in items if item["fileType"] == "application/pdf")
    assert pdf["id"] != admin_pdf["id"]
    pdf_path = f"/api/library/items/{pdf['id']}"
    reviews = []
    for html in (item for item in items if item["fileType"] == "text/html"):
        review = html_detail(client, owner, html)
        review_path = f"/api/library/items/{review['id']}"
        edited = f"<p>Saved {html['filename']}</p>"
        updated = client.put(
            review_path + "/html",
            json={"html": edited, "expected_version": review["htmlVersion"]},
            headers=admin,
        )
        assert updated.status_code == 200, updated.text
        review = client.get(review_path, headers=owner).json()["item"]
        private_path = f"/api/html-documents/{review['htmlDocumentId']}"
        case = client.get(private_path, headers=owner).json()
        assert {"pdf_file_id", "pdf_filename"}.isdisjoint(case)
        assert case["html"] == edited
        saved = client.put(
            private_path + "/chat-messages/message",
            json={"role": "user", "content": "Private review note", "status": "complete"},
            headers=owner,
        )
        assert saved.status_code == 200, saved.text
        reviews.append((review, case, private_path, saved.json()))

    for actor in (admin, owner):
        listing = client.get("/api/library", params={"id": pdf["id"]}, headers=actor).json()
        assert listing["items"][0]["canDelete"] is True
    assert client.delete(pdf_path, headers=admin).status_code == 204
    assert client.delete(pdf_path, headers=admin).status_code == 404
    assert client.get(pdf_path + "/download", headers=owner).status_code == 404
    assert client.get(f"/api/library/items/{admin_pdf['id']}/download", headers=owner).content == (
        pdf_bytes
    )
    for actor in (admin, owner):
        listing = client.get("/api/library", headers=actor).json()["items"]
        assert {item["id"] for item in listing} == {
            admin_pdf["id"],
            *(review["id"] for review, *_ in reviews),
        }
    for review, case, private_path, saved in reviews:
        assert client.get(private_path, headers=owner).json() == case
        shared = client.get(f"/api/library/items/{review['id']}", headers=owner).json()
        assert shared["content"] == case["html"]
        assert shared["item"] == review
        chat_path = private_path + "/chat-messages"
        assert client.get(chat_path, headers=owner).json()["items"] == [saved]
        assert client.get(chat_path, headers=admin).status_code == 404


@pytest.mark.parametrize(
    "shared_html,missing_html,pending_upload",
    [
        (False, False, False),
        (True, False, False),
        (False, True, False),
        (False, False, True),
    ],
    ids=["one-review", "shared-html", "missing-blob", "pending-same-content-upload"],
)
def test_admin_deletes_reviewed_html_and_its_chat_while_keeping_independent_pdf(
    environment, shared_html, missing_html, pending_upload
):
    app, client, (admin, owner) = environment
    assert client.get("/api/library", headers=owner).status_code == 200
    owner_id = app.state.auth.repository.by_username("member")["id"]
    store = app.state.tenants._applications[owner_id].state.documents.store
    pdf_bytes, html_bytes = b"%PDF-1.4 kept after HTML deletion", b"<p>Reviewed HTML</p>"
    pdf, _ = store.save_file("legacy.pdf", "application/pdf", pdf_bytes, retain=True)
    html, _ = store.save_file("legacy.html", "text/html", html_bytes)
    cases = [store.create_html_document(html["id"])]
    if shared_html:
        cases.append(store.create_html_document(html["id"]))
    pdf_metadata = store.get_library_file(pdf["id"])
    html_path = store.file_path(html["id"])
    pdf_path = store.file_path(pdf["id"])

    rows = client.get("/api/library", headers=owner).json()["items"]
    assert {row["fileType"] for row in rows} == {"text/html", "application/pdf"}
    pdf_row = next(row for row in rows if row["fileType"] == "application/pdf")
    review_items = {}
    for row in rows:
        if row["fileType"] == "text/html":
            assert row["canDelete"] is True
            path = f"/api/library/items/{row['id']}"
            detail = client.get(path, headers=owner).json()["item"]
            review_items[detail["htmlDocumentId"]] = detail
            assert client.get(path, headers=admin).json()["item"]["canDelete"] is True
    assert set(review_items) == {case["id"] for case in cases}
    for case in cases:
        stored = client.put(
            f"/api/html-documents/{case['id']}/chat-messages/note",
            json={
                "role": "user",
                "content": f"Private note for {case['id']}",
                "status": "complete",
            },
            headers=owner,
        )
        assert stored.status_code == 200, stored.text

    if missing_html:
        html_path.unlink()
    if pending_upload:
        reuploaded, deduplicated = store.save_file("same-content.html", "text/html", html_bytes)
        assert deduplicated and reuploaded["id"] == html["id"]
        assert store.get_library_file(html["id"])["pending_upload_at"] is not None

    raw_local_id = "file:" + html["id"]
    raw_html_id = app.state.shared_library.ids.ids_for(owner_id, [raw_local_id])[raw_local_id]
    for index, case in enumerate(cases):
        case_id = case["id"]
        item = review_items[case_id]
        assert client.delete(f"/api/library/items/{raw_html_id}", headers=admin).status_code == 404
        public_path = f"/api/library/items/{item['id']}"
        assert client.delete(public_path, headers=admin).status_code == 204
        assert client.delete(public_path, headers=admin).status_code == 404
        assert client.get(public_path, headers=owner).status_code == 404
        assert client.get(f"{public_path}/download", headers=owner).status_code == 404
        assert (
            client.get("/api/library", params={"id": item["id"]}, headers=owner).json()["items"]
            == []
        )
        assert client.get(f"/api/html-documents/{case_id}", headers=owner).status_code == 404
        assert (
            client.get(f"/api/html-documents/{case_id}/chat-messages", headers=owner).status_code
            == 404
        )
        with closing(store._connect()) as connection:
            assert (
                connection.execute(
                    "SELECT COUNT(*) FROM chat_messages WHERE document_id=?", (case_id,)
                ).fetchone()[0]
                == 0
            )

        remaining = cases[index + 1 :]
        for other in remaining:
            other_path = f"/api/html-documents/{other['id']}"
            assert (
                client.get(other_path, headers=owner).json()["html_version"]
                == other["html_version"]
            )
            notes = client.get(other_path + "/chat-messages", headers=owner).json()["items"]
            assert len(notes) == 1 and notes[0]["content"] == f"Private note for {other['id']}"
            assert html_path.read_bytes() == html_bytes
        assert html_path.is_file() == bool(remaining)
        listing = client.get("/api/library", headers=owner).json()["items"]
        assert {row["id"] for row in listing} == {
            pdf_row["id"],
            *(review_items[other["id"]]["id"] for other in remaining),
        }
        assert (
            client.get(f"/api/library/items/{pdf_row['id']}/download", headers=owner).content
            == pdf_bytes
        )
        assert pdf_path.read_bytes() == pdf_bytes
        assert store.get_library_file(pdf["id"]) == pdf_metadata
