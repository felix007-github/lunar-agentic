"""Data Bank uses source-owned content and durable, user-scoped catalog snapshots."""

from contextlib import closing

import pytest

from lunar_api.config import Settings
from tests.database import TestClient
from tests.factories import create_app
from tests.library.reference_fixtures import reference, reference_id, seed_snapshots

ORIGIN = "http://127.0.0.1:5100"
QUOTE = "Example v. Demo, 123 Test 456 (2026)"
HISTORICAL_ROWS = [reference("HISTORICAL-A", "Old A"), reference("HISTORICAL-B", "Old B")]


@pytest.fixture
def environment(tmp_path):
    app = create_app(
        Settings(data_dir=tmp_path, environ={}, env_file=None),
    )
    with TestClient(app, base_url="http://127.0.0.1:8000", headers={"Origin": ORIGIN}) as client:
        yield client, app


def upload(client, entries, document_type="report"):
    result = client.post(
        "/api/library/files",
        files=[("files", row) for row in entries],
        data={"document_type": document_type},
    )
    assert result.status_code == 201, result.text
    return result.json()


def reviewed_html(client, store, html, document_type="report"):
    return upload(client, [html], document_type)["items"][0]


def test_header_filters_combine_before_pagination(environment):
    client, app = environment
    files = [
        ("Alpha statutes.html", "law"),
        ("New Alpha laws.html", "law"),
        ("Alpha report.html", "report"),
        ("Unrelated statutes.html", "law"),
        ("Alpha contract.html", "contract"),
    ]
    uploaded = {
        filename: upload(
            client, [(filename, f"<p>{filename}</p>".encode(), "text/html")], document_type
        )["items"][0]
        for filename, document_type in files
    }
    legacy = app.state.documents.store.save_html_document(
        "Alpha legacy.html", b"<p>Unclassified source</p>"
    )
    params = {"title": "  aLpHa  ", "document_type": ["law", "report", "uncategorized"], "size": 2}
    pages = [
        client.get("/api/library", params=params | {"page": page}).json() for page in (1, 2, 3)
    ]
    assert [page["total"] for page in pages] == [4, 4, 4]
    assert [len(page["items"]) for page in pages] == [2, 2, 0]
    assert {item["title"] for page in pages for item in page["items"]} == {
        "Alpha statutes.html",
        "New Alpha laws.html",
        "Alpha report.html",
        "Alpha legacy.html",
    }
    assert pages[0]["counts"] == {"file": 6, "reference": 0}
    assert client.get("/api/library", params={"title": "alpha"}).json()["total"] == 5
    unclassified = client.get(
        "/api/library",
        params={"title": "alpha", "document_type": "uncategorized", "uploader": " 原始 "},
    ).json()
    assert [item["sourceId"] for item in unclassified["items"]] == [legacy["id"]]
    assert unclassified["uploaderNames"] == ["原始文档"]
    exact = client.get("/api/library", params={"uploader_name": " 原始文档 ", "size": 1}).json()
    assert exact["total"] == 6 and exact["uploaderNames"] == ["原始文档"]
    multiple = client.get(
        "/api/library", params={"uploader_name": ["原始文档", "Unmatched"], "size": 1}
    )
    assert multiple.status_code == 200 and multiple.json() == exact
    oversized = client.get("/api/library", params={"uploader_name": ["原始文档", "x" * 201]})
    assert oversized.status_code == 422
    assert client.get("/api/library", params={"uploader_name": "原始"}).json()["total"] == 0
    assert client.get("/api/library", params={"uploader": "Unmatched"}).json()["total"] == 0
    source_id = uploaded["Alpha statutes.html"]["sourceId"]
    assert client.get("/api/library", params={"title": source_id}).json()["total"] == 0
    assert client.get("/api/library", params={"q": source_id}).json()["total"] == 1
    assert client.get("/api/library", params={"document_type": ["law", "html"]}).status_code == 422


def test_intake_source_filters_combine_before_pagination(environment):
    client, app = environment
    manual_files = {
        name: upload(client, [(name, f"<p>{name}</p>".encode(), "text/html")], document_type)[
            "items"
        ][0]["sourceId"]
        for name, document_type in (
            ("Alpha selected.html", "law"),
            ("Alpha selected report.html", "report"),
            ("Outside selected.html", "law"),
            ("Alpha draft.html", "law"),
        )
    }
    legacy = app.state.documents.store.save_html_document(
        "Alpha selected legacy.html", b"<p>Already retained</p>"
    )
    synced, _ = app.state.documents.store.save_file(
        "Alpha selected sync.html", "text/html", b"<p>Newly retained</p>"
    )
    rows = [reference("HISTORICAL-A", "Old source"), reference("HISTORICAL-B", "Other source")]
    for row in rows:
        row["title"] = "Alpha selected reference " + row["id"]
    seed_snapshots(app.state.library, rows, intake_source="search_import")
    assert client.post("/api/library/import").status_code == 200

    expected_sources = {
        "manual_upload": set(manual_files.values()),
        "existing_sync": {
            item["sourceId"]
            for item in client.get("/api/library", params={"q": synced["id"]}).json()["items"]
        },
        "search_import": {row["id"] for row in rows},
        "unrecorded": {legacy["id"]},
    }
    for channel, expected_ids in expected_sources.items():
        response = client.get("/api/library", params={"intake_source": channel})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["total"] == len(expected_ids)
        assert {item["sourceId"] for item in result["items"]} == expected_ids
    assert client.get("/api/library").json()["total"] == 8

    params = {"intake_source": ["manual_upload", "unrecorded", "manual_upload"], "size": 2}
    pages = [
        client.get("/api/library", params=params | {"page": page}).json() for page in (1, 2, 3)
    ]
    assert [page["total"] for page in pages] == [5, 5, 5]
    assert [len(page["items"]) for page in pages] == [2, 2, 1]
    assert {item["sourceId"] for page in pages for item in page["items"]} == (
        expected_sources["manual_upload"] | expected_sources["unrecorded"]
    )
    assert all(page["counts"] == {"file": 6, "reference": 2} for page in pages)

    combination = client.get(
        "/api/library",
        params={
            "source": "file",
            "q": "selected",
            "title": "alpha",
            "document_type": ["law", "uncategorized"],
            "intake_source": ["manual_upload", "search_import", "unrecorded"],
        },
    ).json()
    assert combination["total"] == 2
    assert {item["sourceId"] for item in combination["items"]} == {
        manual_files["Alpha selected.html"],
        legacy["id"],
    }
    invalid = client.get("/api/library", params={"intake_source": ["manual_upload", "file"]})
    assert invalid.status_code == 422


def test_id_filter_matches_only_complete_visible_ids_before_pagination(environment):
    client, app = environment
    plain = upload(client, [("Archive.html", b"<p>Standalone archive</p>", "text/html")], "law")[
        "items"
    ][0]
    files = upload(
        client,
        [
            ("Case.pdf", b"%PDF-1.4 exact filter", "application/pdf"),
            ("Case.html", b"<p>Paired archive</p>", "text/html"),
        ],
    )["items"]
    seed_snapshots(app.state.library, HISTORICAL_ROWS, intake_source="search_import")
    listing = client.get("/api/library").json()
    assert listing["total"] == 5
    reference_item = next(item for item in listing["items"] if item["source"] == "reference")
    for item in (plain, *files, reference_item):
        identifier = item["id"]
        filtered = client.get("/api/library", params={"id": f"  {identifier}  "}).json()
        assert filtered["total"] == 1 and filtered["items"] == [item]
        assert "uploaderNames" not in filtered
        for partial in (identifier.split(":", 1)[1], identifier[:-1]):
            unmatched = client.get("/api/library", params={"id": partial}).json()
            assert unmatched["total"] == 0 and unmatched["items"] == []

    last = listing["items"][-1]
    page_one = client.get("/api/library", params={"id": last["id"], "size": 1}).json()
    page_two = client.get("/api/library", params={"id": last["id"], "size": 1, "page": 2}).json()
    assert page_one["total"] == page_two["total"] == 1
    assert page_one["items"] == [last] and page_two["items"] == []
    assert listing["counts"] == {"file": 3, "reference": 2}
    expected_counts = {kind: int(last["source"] == kind) for kind in ("file", "reference")}
    assert page_one["counts"] == page_two["counts"] == expected_counts
    assert client.get("/api/library", params={"id": "  "}).json() == listing
    assert client.get("/api/library", params={"id": "x" * 201}).status_code == 422

    compatible = {
        "id": plain["id"],
        "q": "archive",
        "source": "file",
        "title": "archive",
        "document_type": ["law", "report"],
        "intake_source": ["manual_upload", "unrecorded"],
    }
    assert client.get("/api/library", params=compatible).json()["items"] == [plain]
    for other_filter in (
        {"q": "some other value"},
        {"source": "reference"},
        {"title": "Case"},
        {"document_type": "report"},
        {"intake_source": "search_import"},
    ):
        assert client.get("/api/library", params=compatible | other_filter).json()["total"] == 0


def test_id_filter_reads_only_visible_metadata_without_enumerating_documents(
    environment, monkeypatch
):
    client, app = environment
    plain = upload(client, [("Standalone.pdf", b"%PDF-1.4 standalone", "application/pdf")])[
        "items"
    ][0]
    (pdf,) = upload(client, [("Report.pdf", b"%PDF-1.4 report", "application/pdf")])["items"]
    review = reviewed_html(
        client,
        app.state.documents.store,
        ("Report.html", b"<p>Reviewed workbook</p>", "text/html"),
    )
    original_html = upload(client, [("Memo.html", b"<p>Editable memo</p>", "text/html")])["items"][
        0
    ]
    document_id = original_html["htmlDocumentId"]
    saved = client.put(
        f"/api/html-documents/{document_id}/html",
        json={
            "html": "<p>Edited memo</p>",
            "expected_version": original_html["htmlVersion"],
        },
    )
    assert saved.status_code == 200, saved.text
    seed_snapshots(app.state.library, [reference("REAL", "保留参考来源")])
    seed_snapshots(app.state.library, [reference("HIDDEN", "demo") | {"synthetic": True}])
    listed = {item["id"]: item for item in client.get("/api/library").json()["items"]}
    expected_ids = {
        plain["id"],
        review["id"],
        pdf["id"],
        original_html["id"],
        reference_id("REAL"),
    }
    assert listed.keys() == expected_ids

    def forbidden(*_args, **_kwargs):
        pytest.fail("Exact ID lookup must not enumerate resources or read document files")

    library = app.state.library
    monkeypatch.setattr(library, "list_catalog", forbidden)
    monkeypatch.setattr(library, "resolve", forbidden)
    for name in ("list_files", "list_html_documents", "file_path"):
        monkeypatch.setattr(app.state.documents.store, name, forbidden)

    for identifier, expected in listed.items():
        response = client.get("/api/library", params={"id": identifier})
        assert response.status_code == 200, response.text
        assert response.json()["items"] == [expected]

    for hidden_id in (
        "file:" + saved.json()["html_file_id"],
        "file:" + review["htmlFileId"],
        reference_id("HIDDEN"),
        "file:" + "f" * 64,
        "review:" + "f" * 32,
        "reference:" + "f" * 64,
    ):
        response = client.get("/api/library", params={"id": hidden_id})
        assert response.status_code == 200, response.text
        assert response.json()["items"] == []
        assert response.json()["counts"] == {"file": 0, "reference": 0}


def test_listing_accepts_null_characters_and_large_pages(environment):
    client, app = environment
    upload(client, [("Policy.html", b"<p>Fixture policy</p>", "text/html")])
    seed_snapshots(app.state.library, [reference("REAL", "Reference body")])
    original = client.get("/api/library").json()
    assert original["total"] == 2
    assert original["counts"] == {"file": 1, "reference": 1}
    assert original["uploaderNames"] == ["原始文档"]

    for filter_name in ("q", "title", "uploader", "uploader_name"):
        response = client.get("/api/library", params={filter_name: "原始\0文档"})
        assert response.status_code == 200, response.text
        assert response.json() == original | {"items": [], "total": 0}
    mixed = client.get("/api/library", params={"uploader_name": ["原始\0文档", "原始文档"]})
    assert mixed.json() == original

    page = 2**63 + 1
    response = client.get("/api/library", params={"page": page, "size": 2})
    assert response.status_code == 200, response.text
    assert response.json() == original | {"items": [], "page": page, "size": 2}


def test_standalone_uploads_are_listed_downloadable_and_retained(environment):
    client, app = environment
    result = upload(client, [("only.html", b"<p>Standalone HTML</p>", "text/html")])
    assert "reviewCaseId" not in result
    item = result["items"][0]
    assert item["source"] == "file" and item["canDelete"] is True
    assert item["intakeSource"] == "manual_upload"
    assert "reviewCaseId" not in item
    assert item["size"] == len(b"<p>Standalone HTML</p>")
    assert client.get("/api/library").json()["items"] == [item]
    detail = client.get("/api/library/items/" + item["id"]).json()
    assert detail["content"] == "<p>Standalone HTML</p>"
    assert detail["item"]["intakeSource"] == "manual_upload"
    download = client.get("/api/library/items/" + item["id"] + "/download")
    assert download.content == b"<p>Standalone HTML</p>"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert "script-src 'none'" in download.headers["content-security-policy"]
    assert app.state.documents.store.list_files()[0]["retained"] is True


def test_html_uses_one_stable_identity_across_save_download_and_delete(environment):
    client, _app = environment
    original = upload(client, [("only.html", b"<p>Original HTML</p>", "text/html")])["items"][0]
    original_path = "/api/library/items/" + original["id"]
    assert client.patch(original_path, json={"title": "Renamed HTML"}).status_code == 200
    assert client.post(original_path + "/review").status_code == 404
    document_id = original["htmlDocumentId"]
    document_path = "/api/html-documents/" + document_id
    case = client.get(document_path).json()
    assert {"pdf_file_id", "pdf_filename"}.isdisjoint(case)
    assert case["display_name"] == "Renamed HTML"
    assert client.get(document_path + "/chat-messages").json()["items"] == []

    edited = "<p>Saved from Human Loop</p>"
    saved = client.put(
        document_path + "/html", json={"html": edited, "expected_version": case["html_version"]}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["html_file_id"] != case["html_file_id"]
    (row,) = client.get("/api/library").json()["items"]
    assert row["id"] == original["id"] and row["htmlDocumentId"] == document_id
    assert row["title"] == "Renamed HTML"
    assert row["fileType"] == "text/html"
    assert row["documentType"] == "report"
    assert row["intakeSource"] == "manual_upload"
    assert client.get(original_path).json()["content"] == edited
    assert client.get(original_path + "/download").content == edited.encode()
    assert client.delete(original_path).status_code == 204
    assert client.get(original_path).status_code == 404
    assert client.get(document_path + "/chat-messages").status_code == 404
    assert client.get("/api/library").json()["items"] == []


def test_reviewed_html_and_pdf_are_independent_resources(environment):
    client, app = environment
    pdf_content, html_content = b"%PDF-1.4 local", b"<p>Local document</p>"
    (pdf,) = upload(client, [("source.pdf", pdf_content, "application/pdf")])["items"]
    item = reviewed_html(
        client,
        app.state.documents.store,
        ("source.html", html_content, "text/html"),
    )
    case_id = item["htmlDocumentId"]
    assert item["id"] == "html:" + case_id
    assert item["source"] == "file" and item["sourceId"] == case_id
    assert item["intakeSource"] == "manual_upload"
    assert item["canDelete"] is True
    assert item["fileType"] == "text/html"
    assert item["filename"] == item["title"] == "source.html"
    assert item["size"] == len(html_content)
    assert "files" not in item
    listed = {row["fileType"]: row for row in client.get("/api/library").json()["items"]}
    assert set(listed) == {"application/pdf", "text/html"}
    assert listed["text/html"]["id"] == item["id"]
    assert listed["text/html"]["canDelete"] is True
    assert listed["application/pdf"]["id"] == pdf["id"]
    assert listed["application/pdf"]["canDelete"] is True
    assert client.get("/api/library/items/" + item["id"]).json()["content"] == html_content.decode()
    assert client.get("/api/library/items/" + item["id"] + "/download").content == html_content
    raw_path = "/api/library/items/file:" + item["htmlFileId"]
    assert client.delete(raw_path).status_code == 404
    assert client.get(raw_path + "/download").status_code == 404
    pdf_path = "/api/library/items/" + pdf["id"]
    assert client.get(pdf_path).json()["content"] is None
    assert client.get(pdf_path + "/download").content == pdf_content
    assert client.delete(pdf_path).status_code == 204
    case = client.get("/api/html-documents/" + case_id).json()
    assert case["html"] == html_content.decode()
    assert {"pdf_file_id", "pdf_filename"}.isdisjoint(case)


def test_reuploading_pdf_and_html_reuses_independent_resources(environment, monkeypatch):
    client, app = environment
    entries = [
        ("source.pdf", b"%PDF-1.4 reusable", "application/pdf"),
        ("source.html", b"<p>Reusable document</p>", "text/html"),
    ]
    first = upload(client, entries)
    second = upload(client, entries)
    assert "reviewCaseId" not in first and "reviewCaseId" not in second
    assert client.get("/api/html-documents").json()["total"] == 1
    assert client.get("/api/library").json()["total"] == 2
    assert first["items"] == second["items"]
    by_type = {item["fileType"]: item for item in first["items"]}
    pdf, html = by_type["application/pdf"], by_type["text/html"]
    assert pdf["id"] != html["id"]
    original_path = app.state.documents.store.file_path

    def forbid_pdf_read(identifier):
        assert identifier != pdf["sourceId"], "Metadata details must not load the entire PDF"
        return original_path(identifier)

    monkeypatch.setattr(app.state.documents.store, "file_path", forbid_pdf_read)
    assert client.get("/api/library/items/" + pdf["id"]).json()["content"] is None
    assert (
        client.get("/api/library/items/" + html["id"]).json()["content"]
        == "<p>Reusable document</p>"
    )
    assert client.delete("/api/library/items/" + pdf["id"]).status_code == 204
    assert [row["id"] for row in client.get("/api/library").json()["items"]] == [html["id"]]


def test_review_queries_match_each_visible_file_separately(environment):
    client, app = environment
    (pdf,) = upload(
        client, [("Original Case.pdf", b"%PDF-1.4 searchable source", "application/pdf")]
    )["items"]
    html = reviewed_html(
        client,
        app.state.documents.store,
        ("Rendered Document.html", b"<p>Searchable rendered document</p>", "text/html"),
    )
    for query, identifier in (
        ("Original Case", pdf["id"]),
        (pdf["sourceId"], pdf["id"]),
        ("Rendered Document.html", html["id"]),
        (html["sourceId"], html["id"]),
    ):
        response = client.get("/api/library", params={"source": "file", "q": query})
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1, query
        assert [item["id"] for item in response.json()["items"]] == [identifier]
        assert response.json()["counts"] == {"file": 2, "reference": 0}


def test_multiple_files_and_invalid_files_do_not_silently_pair_or_discard_valid_materials(
    environment,
):
    client, _app = environment
    result = upload(
        client,
        [
            ("one.pdf", b"%PDF-1.4 first", "application/pdf"),
            ("two.pdf", b"%PDF-1.4 second", "application/pdf"),
            ("one.html", b"<p>Good</p>", "text/html"),
            ("broken.html", b"<script>unclosed", "text/html"),
            ("unsupported.exe", b"not accepted", "application/octet-stream"),
        ],
    )
    assert len(result["items"]) == 3 and len(result["skipped"]) == 2
    assert "reviewCaseId" not in result
    assert client.get("/api/html-documents").json()["total"] == 1


def test_sync_is_idempotent_and_historical_references_stay_available(environment):
    client, app = environment
    old, _ = app.state.documents.store.save_file("old.html", "text/html", b"<p>Existing upload</p>")
    seed_snapshots(app.state.library, HISTORICAL_ROWS, intake_source="search_import")
    first = client.post("/api/library/import")
    assert first.status_code == 200, first.text
    assert first.json() == {"files": 1, "references": 0, "skippedSynthetic": 0, "warnings": []}
    items = client.get("/api/library", params={"source": "reference"}).json()["items"]
    assert len(items) == 2 and not any(item["synthetic"] for item in items)
    assert {item["intakeSource"] for item in items} == {"search_import"}
    file_item = client.get("/api/library", params={"q": old["id"]}).json()["items"][0]
    file_route = "/api/library/items/" + file_item["id"]
    assert client.get(file_route).json()["item"]["intakeSource"] == "existing_sync"
    assert client.post("/api/library/import").json()["references"] == 0
    assert client.post("/api/library/import").json()["files"] == 0
    for item in items:
        detail = client.get("/api/library/items/" + item["id"])
        assert detail.status_code == 200 and detail.json()["content"]
        assert detail.json()["item"]["intakeSource"] == "search_import"
        assert client.get("/api/library/items/" + item["id"] + "/download").status_code == 200
    again = client.post("/api/library/import").json()
    assert again["warnings"] == [] and again["references"] == 0
    assert again["skippedSynthetic"] == 0
    assert client.get("/api/library").json()["counts"] == {"file": 1, "reference": 2}


def test_existing_library_records_keep_unknown_intake_when_reused(environment):
    client, app = environment
    store = app.state.documents.store
    library = app.state.library
    filename, content = "legacy.html", b"<p>Already retained</p>"
    old = store.save_html_document(filename, content)
    file_route = "/api/library/items/html:" + old["id"]
    seed_snapshots(library, HISTORICAL_ROWS, intake_source="search_import")
    with closing(library._connect()) as db, db:
        db.executescript(
            "ALTER TABLE library_files DROP COLUMN intake_source;"
            "ALTER TABLE library_references DROP COLUMN intake_source;"
        )
    for _ in range(2):
        type(store)(store.data_dir, database=store.database)
        type(library)(store)

    assert client.get(file_route).json()["item"]["intakeSource"] is None
    assert client.post("/api/library/import").json()["files"] == 0
    repeated_upload = upload(client, [(filename, content, "text/html")])
    assert repeated_upload["items"][0]["intakeSource"] is None

    items = client.get("/api/library", params={"source": "reference"}).json()["items"]
    assert {item["sourceId"]: item["intakeSource"] for item in items} == {
        "HISTORICAL-A": None,
        "HISTORICAL-B": None,
    }
    historic_reference = next(item for item in items if item["sourceId"] == "HISTORICAL-A")
    detail = client.get("/api/library/items/" + historic_reference["id"]).json()
    assert detail["content"] == "Old A"
    assert detail["item"]["intakeSource"] is None


def test_chat_citations_are_excluded_from_data_bank_and_retain_original_links(environment):
    client, app = environment
    chat = client.post("/api/legal/conversations", json={}).json()
    uploaded = client.post(
        "/api/citations/documents",
        files={"file": ("chat.html", f"<p>See {QUOTE}.</p>".encode(), "text/html")},
        data={"conversationId": chat["id"]},
    ).json()
    identifier = "citation:" + uploaded["id"]
    listing = client.get("/api/library").json()
    assert listing["total"] == 0 and listing["counts"] == {"file": 0, "reference": 0}
    assert client.get("/api/library", params={"source": "citation"}).status_code == 422
    for suffix in ("", "/download"):
        assert client.get("/api/library/items/" + identifier + suffix).status_code == 404
    assert client.delete("/api/library/items/" + identifier).status_code == 404
    exported = client.get(f"/api/citations/documents/{uploaded['id']}/export")
    assert exported.status_code == 200 and QUOTE in exported.text
    original = client.get(f"/api/citations/documents/{uploaded['id']}")
    assert original.status_code == 200
    assert original.json()["conversationId"] == chat["id"]
    assert client.get("/api/legal/conversations/" + chat["id"]).status_code == 200
    assert app.state.documents.store.list_files() == []
    imported = client.post("/api/library/import")
    assert imported.status_code == 200
    assert imported.json() == {"files": 0, "references": 0, "skippedSynthetic": 0, "warnings": []}
    assert client.get("/api/library").json()["counts"] == {"file": 0, "reference": 0}
    assert client.get("/api/library", params={"q": "chat.html"}).json()["total"] == 0
    assert client.get("/api/library/items/" + identifier).status_code == 404
    assert client.get(f"/api/citations/documents/{uploaded['id']}/export").text == exported.text


def test_query_filters_pagination_and_malformed_ids_are_bounded(environment):
    client, app = environment
    upload(client, [("中文资料.html", b"<p>Library</p>", "text/html")])
    seed_snapshots(app.state.library, HISTORICAL_ROWS)
    result = client.get("/api/library", params={"q": "中文", "source": "file", "size": 1}).json()
    assert result["total"] == 1 and len(result["items"]) == 1
    assert result["counts"] == {"file": 1, "reference": 2}
    assert client.get("/api/library", params={"page": 2, "size": 2}).json()["total"] == 3
    for params in (
        {"page": 0},
        {"size": 101},
        {"q": "x" * 201},
        {"source": "unknown"},
        {"source": "citation"},
    ):
        assert client.get("/api/library", params=params).status_code == 422
    for identifier in (
        "file:not-a-hash",
        "reference:" + "f" * 64,
        "citation:" + "f" * 32,
        "review:not-a-hash",
        "review:" + "f" * 32,
    ):
        assert client.get("/api/library/items/" + identifier).status_code == 404
