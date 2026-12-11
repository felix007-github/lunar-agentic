"""Renaming a private library title preserves bytes, provenance, filters and source identity."""

from datetime import datetime
from urllib.parse import unquote

import pytest

from lunar_api.services.library.service import LibraryService
from tests.library.reference_fixtures import reference, seed_snapshots
from tests.library.test_data_bank_isolation import REFERENCE, seed_user_references
from tests.library.test_data_bank_isolation import environment as authenticated_environment
from tests.library.test_library import ORIGIN, upload
from tests.library.test_library import environment as environment

__all__ = ["authenticated_environment"]


def rename(client, item, title, **options):
    response = client.patch("/api/library/items/" + item["id"], json={"title": title}, **options)
    assert response.status_code == 200, response.text
    return response.json()["item"]


def download_filename(response):
    return unquote(response.headers["content-disposition"].split("UTF-8''", 1)[1])


def assert_renamed(before, after, title):
    assert after == before | {"title": title, "lastModifiedAt": after["lastModifiedAt"]}
    assert datetime.fromisoformat(after["lastModifiedAt"]) > datetime.fromisoformat(
        before["lastModifiedAt"]
    )


def test_standalone_rename_persists_after_reload_and_keeps_original_source(environment):
    client, app = environment
    original = b"<p>Content stays byte-for-byte identical.</p>"
    item = upload(client, [("original.html", original, "text/html")])["items"][0]
    updated = rename(client, item, "  项目研究记录  ")
    assert_renamed(item, updated, "项目研究记录")
    detail = client.get("/api/library/items/" + item["id"]).json()
    assert detail["item"] == updated and detail["content"].encode() == original
    reopened = LibraryService(app.state.documents.store)
    assert reopened.detail(item["id"])["item"] == updated
    assert reopened.list(title="项目研究", document_type=["report", "law"])["items"] == [updated]
    assert reopened.list(title="original")["total"] == 0
    assert reopened.list(q="original.html")["items"] == [updated]
    assert upload(client, [("again.html", original, "text/html")])["items"] == [updated]
    row = app.state.documents.store.get_file(item["sourceId"])
    assert row["filename"] == "original.html"
    downloaded = client.get("/api/library/items/" + item["id"] + "/download")
    assert downloaded.content == original
    assert download_filename(downloaded) == "项目研究记录.html"
    assert downloaded.headers["content-type"].startswith("text/html")
    assert "script-src 'none'" in downloaded.headers["content-security-policy"]


def test_rename_a_pair_does_not_rename_other_cases_or_its_component_files(environment):
    client, app = environment
    pdf = ("shared.pdf", b"%PDF-1.4 rename source", "application/pdf")
    first = upload(client, [pdf, ("first.html", b"<p>First case</p>", "text/html")], "law")
    second = upload(client, [pdf, ("second.html", b"<p>Second case</p>", "text/html")], "report")
    group, other = first["items"][0], second["items"][0]
    renamed = rename(client, group, "法规修订核对")
    assert_renamed(group, renamed, "法规修订核对")
    assert client.get("/api/library/items/" + other["id"]).json()["item"] == other
    for variant in group["files"]:
        route = "/api/library/items/" + variant["id"]
        component = client.get(route).json()["item"]
        assert component["title"] == component["filename"] == variant["filename"]
        assert client.patch(route, json={"title": "Forbidden alias rename"}).status_code == 409
        assert download_filename(client.get(route + "/download")) == variant["filename"]
    downloaded = client.get("/api/library/items/" + group["id"] + "/download")
    assert downloaded.content == b"<p>First case</p>"
    assert download_filename(downloaded) == "法规修订核对.html"
    assert downloaded.headers["content-type"].startswith("text/html")
    assert "script-src 'none'" in downloaded.headers["content-security-policy"]
    assert len(app.state.documents.store.list_files()) == 3


def test_reference_rename_preserves_historical_content_and_provenance(environment):
    client, app = environment
    source = reference("HISTORICAL", "Historical content")
    seed_snapshots(app.state.library, [source])
    item = next(
        row for row in client.get("/api/library").json()["items"] if row["sourceId"] == source["id"]
    )
    renamed = rename(client, item, "本地阅读笔记")
    assert_renamed(item, renamed, "本地阅读笔记")
    assert renamed["sources"][0]["title"] == source["title"]
    detail = client.get("/api/library/items/" + item["id"]).json()
    assert detail["item"]["title"] == "本地阅读笔记"
    assert detail["item"]["sources"][0]["title"] == source["title"]
    assert detail["content"] == source["text"]
    downloaded = client.get("/api/library/items/" + item["id"] + "/download")
    assert download_filename(downloaded) == "本地阅读笔记.txt"
    assert downloaded.content == source["text"].encode()


@pytest.mark.parametrize(
    "title", ["", "   ", ".", "..", "a/b", "a\\b", "a\nb", "a\tb", "a\x85b", "名" * 181, None, 12]
)
def test_invalid_names_are_rejected_without_changing_the_record(environment, title):
    client, _app = environment
    item = upload(client, [("unchanged.html", b"<p>Unchanged source</p>", "text/html")])["items"][0]
    response = client.patch("/api/library/items/" + item["id"], json={"title": title})
    assert response.status_code == 422, response.text
    assert client.get("/api/library/items/" + item["id"]).json()["item"] == item


def test_max_length_name_and_correct_download_extension(environment):
    client, _app = environment
    item = upload(client, [("source.pdf", b"%PDF-1.4 unchanged PDF", "application/pdf")])["items"][
        0
    ]
    title = "名" * 175 + ".html"
    assert len(title) == 180
    updated = rename(client, item, title)
    assert updated["title"] == title and updated["filename"] == "source.pdf"
    downloaded = client.get("/api/library/items/" + item["id"] + "/download")
    assert download_filename(downloaded) == "名" * 175 + ".pdf"
    assert downloaded.content == b"%PDF-1.4 unchanged PDF"


def test_shared_rename_requires_origin_and_management_rights_and_rejects_other_fields(
    authenticated_environment,
):
    app, client, (owner, member) = authenticated_environment
    response = client.post(
        "/api/library/files",
        headers=owner,
        data={"document_type": "business"},
        files=[("files", ("private.html", b"<p>Private upload</p>", "text/html"))],
    )
    assert response.status_code == 201, response.text
    item = response.json()["items"][0]
    route = "/api/library/items/" + item["id"]
    assert (
        client.patch(route, headers={"Origin": ORIGIN}, json={"title": "No login"}).status_code
        == 401
    )
    assert client.patch(route, headers=member, json={"title": "Foreign"}).status_code == 403
    denied_origin = {**owner, "Origin": "http://untrusted.invalid"}
    assert (
        client.patch(route, headers=denied_origin, json={"title": "Wrong origin"}).status_code
        == 403
    )
    for extra in (
        {"document_type": "law"},
        {"uploaderName": "Forged author"},
        {"content": "Changed"},
    ):
        assert (
            client.patch(route, headers=owner, json={"title": "Allowed", **extra}).status_code
            == 422
        )
    updated = rename(client, item, "当前用户资料", headers=owner)
    assert_renamed(item, updated, "当前用户资料")
    seed_user_references(app, client, owner, "owner", [REFERENCE])
    reference_item = next(
        row
        for row in client.get("/api/library", headers=owner).json()["items"]
        if row.get("sourceId") == REFERENCE["id"]
    )
    reference_route = "/api/library/items/" + reference_item["id"]
    assert (
        client.patch(reference_route, headers=member, json={"title": "Foreign ref"}).status_code
        == 403
    )
    seed_user_references(app, client, member, "member", [REFERENCE])
    rename(client, reference_item, "Owner's reference", headers=owner)
    member_reference = next(
        row
        for row in client.get("/api/library", headers=member).json()["items"]
        if row.get("sourceId") == reference_item["sourceId"] and row["canRename"]
    )
    assert member_reference["id"] != reference_item["id"]
    rename(client, member_reference, "Member's reference", headers=member)
    assert client.get(reference_route, headers=owner).json()["item"]["title"] == "Owner's reference"
    assert (
        client.get(reference_route, headers=member).json()["item"]["title"] == "Owner's reference"
    )
    assert (
        client.get("/api/library/items/" + member_reference["id"], headers=owner).json()["item"][
            "title"
        ]
        == "Member's reference"
    )


@pytest.mark.parametrize(
    "identifier", ["file:" + "a" * 64, "review:" + "b" * 32, "reference:" + "c" * 64]
)
def test_unknown_private_items_return_not_found(environment, identifier):
    client, _app = environment
    response = client.patch("/api/library/items/" + identifier, json={"title": "New title"})
    assert response.status_code == 404, response.text
