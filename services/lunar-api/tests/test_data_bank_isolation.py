"""Data Bank shares resources while preserving ownership and private business records."""

import hashlib
import re
from contextlib import asynccontextmanager

import pytest

from lunar_api.app import create_app
from lunar_api.auth import SESSION_COOKIE
from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from tests.database import TestClient, database_for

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
    assert {"ownerId", "localId", "source"}.isdisjoint(item)
    for variant in item.get("files", []):
        assert re.fullmatch(r"[0-9a-f]{12}", variant["id"])
        assert {"ownerId", "localId", "sourceId"}.isdisjoint(variant)


class Tools:
    url = "http://tools.invalid"

    def __init__(self):
        self.offline = False
        self.rows = [dict(REFERENCE)]

    @asynccontextmanager
    async def session(self):
        if self.offline:
            raise ServiceError(503, "The controlled tools service is offline")
        yield self

    @property
    def manifest(self):
        return {
            "documents": [
                {key: value for key, value in row.items() if key != "text"} for row in self.rows
            ]
        }

    fingerprint = "a" * 64

    async def get(self, identifier):
        return dict(next(row for row in self.rows if row["id"] == identifier))

    async def verify(self):
        return None


@pytest.fixture
def environment(tmp_path):
    database = database_for(tmp_path / "database")
    settings = Settings(data_dir=tmp_path / "files", env_file=None, environ={})
    tools = Tools()
    app = create_app(settings, overrides={"database": database, "tools_client": tools})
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
        yield app, client, tools, identities


def test_shared_pdf_opens_inline_only_for_an_authenticated_request(environment):
    _app, client, _tools, (owner, member) = environment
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
    group = uploaded.json()["items"][0]
    pdf_item = next(file for file in group["files"] if file["contentType"] == "application/pdf")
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
        f"/api/library/items/{group['id']}/download",
        params={"inline": "true"},
        headers=navigation_headers,
    )
    assert html.status_code == 200
    assert html.headers["content-disposition"].startswith("attachment;")
    assert "script-src 'none'" in html.headers["content-security-policy"]


def test_shared_library_id_filter_requires_the_complete_visible_id(environment):
    app, client, tools, (owner, member) = environment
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

    restarted = create_app(
        app.state.settings, overrides={"database": app.state.database, "tools_client": tools}
    )
    with TestClient(restarted, base_url="http://127.0.0.1:8000") as after_restart:
        result = after_restart.get("/api/library", headers=member)
        assert result.status_code == 200, result.text
        assert {item["id"] for item in result.json()["items"]} == {item["id"] for item in uploads}


def test_library_assets_are_shared_with_owner_or_admin_management(environment):
    app, client, tools, (owner, member) = environment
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
    imported = client.post("/api/library/import", headers=owner)
    assert imported.status_code == 200, imported.text
    assert imported.json() == {"files": 0, "references": 1, "skippedSynthetic": 0, "warnings": []}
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
    tools.offline = True
    offline = client.post("/api/library/import", headers=owner)
    assert offline.status_code == 200
    assert offline.json()["warnings"]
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
    _app, client, tools, (owner, member) = environment
    tools.rows.append(
        dict(REFERENCE)
        | {
            "id": "PUBLIC-DEMO-2",
            "title": "Another regional source",
            "jurisdiction": "California",
            "year": 2021,
        }
    )
    original = [dict(row) for row in tools.rows]
    assert client.post("/api/library/import", headers=owner).json()["references"] == 2
    listing = client.get("/api/library", headers=owner).json()
    assert listing["total"] == 2 and listing["counts"] == {"file": 0, "reference": 2}
    owner_items = {item["sourceId"]: item["id"] for item in listing["items"]}
    for item in listing["items"]:
        assert_public_item(item)
        assert len(item["sources"]) == 1
        assert item["sources"][0]["sourceId"] == item["sourceId"]

    assert client.post("/api/library/import", headers=member).json()["references"] == 2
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
    assert tools.rows == original
    assert client.post("/api/library/import", headers=owner).json()["references"] == 1
    assert client.post("/api/library/import", headers=member).json()["references"] == 0
    assert client.get("/api/library", headers=owner).json()["total"] == 4
    assert client.get("/api/library", headers=member).json()["total"] == 4


def test_hidden_legacy_demo_rows_do_not_receive_public_links(environment):
    from tests.test_library_deduplication import _seed_snapshots, _stored_rows

    app, client, tools, (owner, member) = environment
    assert client.get("/api/library", headers=owner).status_code == 200
    identifier = app.state.auth.repository.by_username("owner")["id"]
    library = app.state.tenants._applications[identifier].state.library
    legacy = [
        dict(REFERENCE) | {"id": "LEGACY-SAMPLE-A", "synthetic": True},
        dict(REFERENCE) | {"id": "LEGACY-SAMPLE-B", "synthetic": True},
    ]
    _seed_snapshots(library, legacy)
    tools.rows = [dict(row) for row in legacy]
    synced = client.post("/api/library/import", headers=owner)
    assert synced.status_code == 200
    assert synced.json() == {
        "files": 0,
        "references": 0,
        "skippedSynthetic": 2,
        "warnings": [],
    }
    assert len(_stored_rows(library)) == 2
    for identity in (owner, member):
        listing = client.get("/api/library", headers=identity).json()
        assert listing["total"] == 0 and listing["counts"] == {"file": 0, "reference": 0}
    aliases = [
        "reference:" + hashlib.sha256(row["id"].encode("utf-8")).hexdigest() for row in legacy
    ]
    for alias in aliases:
        route = f"/api/library/items/{alias}"
        for identity in (owner, member):
            for suffix in ("", "/download"):
                assert client.get(route + suffix, headers=identity).status_code == 404
            assert client.delete(route, headers=identity).status_code == 404
    assert client.post("/api/library/import", headers=owner).json()["references"] == 0
    assert len(_stored_rows(library)) == 2
    assert tools.rows == legacy


@pytest.mark.parametrize("paired", (False, True), ids=("standalone", "paired"))
def test_admin_saves_another_users_html_without_access_to_private_chat(environment, paired):
    _app, client, _tools, (admin, uploader) = environment
    original = b"<p>Shared original</p>"
    editable = [("files", ("shared.html", original, "text/html"))]
    uploads = (
        editable + [("files", ("source.pdf", b"%PDF-1.4 source", "application/pdf"))]
        if paired
        else editable
    )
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
        files=uploads,
        data={"document_type": "law"},
        headers=uploader,
    )
    assert uploaded.status_code == 201, uploaded.text
    shared = uploaded.json()["items"][0]
    detail = client.get(f"/api/library/items/{shared['id']}", headers=admin).json()["item"]
    assert detail["canEdit"] is True and detail["canOpenPrivateWorkspace"] is False
    assert detail["requiresReview"] is not paired
    assert "reviewCaseId" not in detail

    open_path = f"/api/library/items/{shared['id']}/review"
    assert client.post(open_path, headers={"Origin": ORIGIN}).status_code == 401
    opened = client.post(open_path, headers=admin)
    assert opened.status_code == 200, opened.text
    review = opened.json()
    assert set(review) == {"itemId"}
    review_path = f"/api/library/items/{review['itemId']}"
    owned_review = client.get(review_path, headers=uploader).json()["item"]
    assert_public_item(owned_review)
    case_id = owned_review["reviewCaseId"]
    assert owned_review["canOpenPrivateWorkspace"] is True
    if paired:
        assert review["itemId"] == shared["id"]
        html_file = next(file for file in shared["files"] if file["contentType"] == "text/html")
        assert (
            client.post(f"/api/library/items/{html_file['id']}/review", headers=admin).json()
            == review
        )
    assert client.post(open_path, headers=uploader).json() == review

    private_path = f"/api/review-cases/{case_id}"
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
            private_path + "/html", json={"html": "<p>Forbidden</p>"}, headers=admin
        ).status_code
        == 404
    )

    edited = "<p>Administrator's edit</p>"
    assert (
        client.put(
            review_path + "/html", json={"html": edited}, headers={"Origin": ORIGIN}
        ).status_code
        == 401
    )
    saved = client.put(review_path + "/html", json={"html": edited}, headers=admin)
    assert saved.status_code == 200, saved.text
    saved_item = saved.json()["item"]
    assert_public_item(saved_item)
    assert saved_item["id"] == review["itemId"]
    assert saved_item["canOpenPrivateWorkspace"] is False
    assert "reviewCaseId" not in saved_item
    assert client.get(review_path + "/download", headers=uploader).content == edited.encode()
    assert client.get(f"/api/library/items/{own_id}/download", headers=admin).content == original
    assert client.get(chat_path, headers=uploader).json()["items"] == [saved_message.json()]


def test_shared_pairs_keep_private_workspaces_and_files_survive_review_deletion(
    environment,
):
    _app, client, _tools, (owner, member) = environment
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
    assert len(value["items"]) == 1
    group = value["items"][0]
    assert_public_item(group)
    assert "reviewCaseId" not in group
    owner_detail = client.get(f"/api/library/items/{group['id']}", headers=owner).json()["item"]
    case_id = owner_detail["reviewCaseId"]
    assert group["canOpenPrivateWorkspace"] is True
    assert client.get("/api/library", headers=owner).json()["counts"] == {
        "file": 1,
        "reference": 0,
    }
    shared = client.get("/api/library", headers=member).json()
    assert shared["total"] == 1
    assert shared["items"][0]["canOpenPrivateWorkspace"] is False
    assert shared["items"][0]["canEdit"] is False
    assert "reviewCaseId" not in shared["items"][0]
    assert client.get(f"/api/review-cases/{case_id}", headers=member).status_code == 404
    assert (
        client.post(f"/api/library/items/{group['id']}/review", headers=member).status_code == 403
    )
    assert (
        client.put(
            f"/api/library/items/{group['id']}/html",
            json={"html": "<p>Forbidden</p>"},
            headers=member,
        ).status_code
        == 403
    )
    assert len(group["files"]) == 2
    for item in [group, *group["files"]]:
        assert client.delete(f"/api/library/items/{item['id']}", headers=owner).status_code == 409
        assert client.delete(f"/api/library/items/{item['id']}", headers=member).status_code == 403
        for suffix in ("", "/download"):
            route = f"/api/library/items/{item['id']}{suffix}"
            assert client.get(route, headers=owner).status_code == 200
            assert client.get(route, headers=member).status_code == 200
    assert client.delete(f"/api/library/reviews/{group['id']}", headers=member).status_code == 403
    assert client.delete(f"/api/library/reviews/{case_id}", headers=member).status_code == 404
    assert client.delete(f"/api/library/reviews/{case_id}", headers=owner).status_code == 404
    assert client.delete(f"/api/library/reviews/{group['id']}", headers=owner).status_code == 204
    assert client.get(f"/api/review-cases/{case_id}", headers=owner).status_code == 404
    assert client.get(f"/api/library/items/{group['id']}", headers=owner).status_code == 404
    standalone = client.get("/api/library", headers=owner).json()
    assert standalone["total"] == 2 and standalone["counts"] == {"file": 2, "reference": 0}
    assert {item["id"] for item in standalone["items"]} == {item["id"] for item in group["files"]}
    assert client.get("/api/library", headers=member).json()["total"] == 2
    for item in group["files"]:
        current = client.get(f"/api/library/items/{item['id']}", headers=owner)
        assert current.status_code == 200
        assert current.json()["item"]["canDelete"] is True
        assert "reviewCaseId" not in current.json()["item"]
        assert client.delete(f"/api/library/items/{item['id']}", headers=owner).status_code == 204
    assert client.get("/api/library", headers=owner).json()["total"] == 0


def test_data_bank_review_deletion_retains_legacy_files_and_checks_the_current_user(environment):
    app, client, _tools, (owner, member) = environment
    assert client.get("/api/library", headers=owner).status_code == 200
    identifier = app.state.auth.repository.by_username("owner")["id"]
    store = app.state.tenants._applications[identifier].state.documents.store
    pdf, _ = store.save_file("legacy.pdf", "application/pdf", b"%PDF-1.4 legacy retained source")
    html, _ = store.save_file("legacy.html", "text/html", b"<p>Legacy preserved from Data Bank</p>")
    review = store.create_review_case(pdf["id"], html["id"])
    group = client.get("/api/library", headers=owner).json()["items"][0]
    assert_public_item(group)
    assert "reviewCaseId" not in group
    detail = client.get(f"/api/library/items/{group['id']}", headers=owner).json()["item"]
    assert detail["reviewCaseId"] == review["id"]
    assert {item["filename"] for item in group["files"]} == {"legacy.pdf", "legacy.html"}
    legacy_path = f"/api/library/reviews/shared:{identifier}:review:{review['id']}"
    assert client.delete(legacy_path, headers=owner).status_code == 404
    assert client.get(f"/api/review-cases/{review['id']}", headers=owner).status_code == 200
    public_path = f"/api/library/reviews/{group['id']}"
    assert client.delete(public_path, headers=member).status_code == 403
    assert client.delete(public_path, headers=owner).status_code == 204
    assert client.get(f"/api/review-cases/{review['id']}", headers=owner).status_code == 404
    assert client.get("/api/library", headers=owner).json()["total"] == 2
    assert all(row["retained"] for row in store.list_files())
    for local in (pdf, html):
        legacy_path = f"/api/library/items/file:{local['id']}/download"
        assert client.get(legacy_path, headers=owner).status_code == 404
    expected = {
        "legacy.pdf": b"%PDF-1.4 legacy retained source",
        "legacy.html": b"<p>Legacy preserved from Data Bank</p>",
    }
    for item in group["files"]:
        download = client.get(f"/api/library/items/{item['id']}/download", headers=owner)
        assert download.status_code == 200 and download.content == expected[item["filename"]]
