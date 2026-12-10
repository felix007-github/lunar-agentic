"""Data Bank uses source-owned content and durable, user-scoped MCP snapshots."""

import copy
import json
from contextlib import asynccontextmanager, closing
from types import SimpleNamespace

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from tests.database import TestClient
from tests.factories import create_app

ORIGIN = "http://127.0.0.1:5100"
QUOTE = "Example v. Demo, 123 Test 456 (2026)"


def reference(identifier, text):
    return {
        "id": identifier,
        "title": "检索资料 " + identifier,
        "jurisdiction": "示例地区",
        "year": 2026,
        "topic": "测试资料",
        "synthetic": False,
        "text": text,
    }


class Tools:
    url = "http://tools.invalid"

    def __init__(self):
        self.rows = [
            reference("DEMO-A", "First controlled source"),
            reference("DEMO-B", "Second source"),
        ]
        self.fingerprint = "a" * 64
        self.offline = False
        self.fail_after = None
        self.changed = False
        self.calls = []
        self.verifications = 0

    @asynccontextmanager
    async def session(self):
        if self.offline:
            raise ServiceError(503, "Test tool offline")
        manifest = {
            "documents": [
                {key: value for key, value in row.items() if key != "text"} for row in self.rows
            ]
        }
        yield SimpleNamespace(
            manifest=manifest, fingerprint=self.fingerprint, get=self.get, verify=self.verify
        )

    async def manifest(self):
        return {"documents": self.rows, "fingerprint": self.fingerprint}

    async def get(self, identifier):
        self.calls.append(identifier)
        if identifier == self.fail_after:
            raise ServiceError(502, "Test tool interrupted")
        return copy.deepcopy(next(row for row in self.rows if row["id"] == identifier))

    async def verify(self):
        self.verifications += 1
        if self.changed:
            raise ServiceError(409, "Test catalog changed")


class Model:
    def __init__(self):
        self.calls = 0

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        self.calls += 1
        blocks = json.loads(messages[-1]["content"])["blocks"]
        return json.dumps(
            {
                "citations": [
                    {"blockId": block["id"], "quote": QUOTE, "kind": "case", "occurrence": 0}
                    for block in blocks
                    if QUOTE in block["text"]
                ]
            }
        )


@pytest.fixture
def environment(tmp_path):
    tools, model = Tools(), Model()
    app = create_app(
        Settings(data_dir=tmp_path, environ={}, env_file=None),
        overrides={"tools_client": tools, "citation_provider": model},
    )
    with TestClient(app, base_url="http://127.0.0.1:8000", headers={"Origin": ORIGIN}) as client:
        yield client, app, tools, model


def upload(client, entries, document_type="report"):
    result = client.post(
        "/api/library/files",
        files=[("files", row) for row in entries],
        data={"document_type": document_type},
    )
    assert result.status_code == 201, result.text
    return result.json()


def test_header_filters_combine_before_pagination(environment):
    client, app, _tools, _model = environment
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
    legacy, _ = app.state.documents.store.save_file(
        "Alpha legacy.html", "text/html", b"<p>Unclassified source</p>"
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
    client, app, tools, _model = environment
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
    legacy, _ = app.state.documents.store.save_file(
        "Alpha selected legacy.html", "text/html", b"<p>Already retained</p>", retain=True
    )
    synced, _ = app.state.documents.store.save_file(
        "Alpha selected sync.html", "text/html", b"<p>Newly retained</p>"
    )
    for row in tools.rows:
        row["title"] = "Alpha selected reference " + row["id"]
    assert client.post("/api/library/import").status_code == 200

    expected_sources = {
        "manual_upload": set(manual_files.values()),
        "existing_sync": {synced["id"]},
        "search_import": {row["id"] for row in tools.rows},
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
    client, _app, _tools, _model = environment
    plain = upload(client, [("Archive.html", b"<p>Standalone archive</p>", "text/html")], "law")[
        "items"
    ][0]
    pair = upload(
        client,
        [
            ("Case.pdf", b"%PDF-1.4 exact filter", "application/pdf"),
            ("Case.html", b"<p>Paired archive</p>", "text/html"),
        ],
    )["items"][0]
    assert client.post("/api/library/import").status_code == 200
    listing = client.get("/api/library").json()
    assert listing["total"] == 4
    reference_item = next(item for item in listing["items"] if item["source"] == "reference")
    for item in (plain, pair, reference_item):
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
    assert listing["counts"] == {"file": 2, "reference": 2}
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
    from tests.test_library_deduplication import _identifier, _seed_snapshots

    client, app, tools, _model = environment
    plain = upload(client, [("Standalone.pdf", b"%PDF-1.4 standalone", "application/pdf")])[
        "items"
    ][0]
    pair = upload(
        client,
        [
            ("Pair.pdf", b"%PDF-1.4 paired", "application/pdf"),
            ("Pair.html", b"<p>Paired workbook</p>", "text/html"),
        ],
    )["items"][0]
    original_html = upload(client, [("Memo.html", b"<p>Editable memo</p>", "text/html")])["items"][
        0
    ]
    opened = client.post(f"/api/library/items/{original_html['id']}/review")
    assert opened.status_code == 200, opened.text
    case_id = opened.json()["reviewCaseId"]
    saved = client.put(f"/api/review-cases/{case_id}/html", json={"html": "<p>Edited memo</p>"})
    assert saved.status_code == 200, saved.text
    tools.rows = [reference("REAL", "保留参考来源")]
    assert client.post("/api/library/import").status_code == 200
    _seed_snapshots(app.state.library, [reference("HIDDEN", "demo") | {"synthetic": True}])
    listed = {item["id"]: item for item in client.get("/api/library").json()["items"]}
    expected_ids = {plain["id"], pair["id"], f"review:{case_id}", _identifier("REAL")}
    assert listed.keys() == expected_ids

    def forbidden(*_args, **_kwargs):
        pytest.fail("Exact ID lookup must not enumerate resources or read document files")

    library = app.state.library
    for name in ("_file_items", "_reference_items", "resolve"):
        monkeypatch.setattr(library, name, forbidden)
    for name in ("list_files", "list_review_cases", "file_path"):
        monkeypatch.setattr(app.state.documents.store, name, forbidden)

    for identifier, expected in listed.items():
        response = client.get("/api/library", params={"id": identifier})
        assert response.status_code == 200, response.text
        assert response.json()["items"] == [expected]

    for hidden_id in (
        original_html["id"],
        "file:" + saved.json()["html_file_id"],
        *(variant["id"] for variant in pair["files"]),
        _identifier("HIDDEN"),
        "file:" + "f" * 64,
        "review:" + "f" * 32,
        "reference:" + "f" * 64,
    ):
        response = client.get("/api/library", params={"id": hidden_id})
        assert response.status_code == 200, response.text
        assert response.json()["items"] == []
        assert response.json()["counts"] == {"file": 0, "reference": 0}


def test_standalone_uploads_are_listed_downloadable_and_retained(environment):
    client, app, tools, model = environment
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
    assert tools.calls == [] and model.calls == 0


def test_standalone_html_opens_and_saves_through_the_review_case_api(environment):
    client, _app, _tools, _model = environment
    original = upload(client, [("only.html", b"<p>Original HTML</p>", "text/html")])["items"][0]
    original_path = "/api/library/items/" + original["id"]
    assert client.patch(original_path, json={"title": "Renamed HTML"}).status_code == 200
    response = client.post(original_path + "/review")
    assert response.status_code == 200, response.text
    case_id = response.json()["reviewCaseId"]
    case_path = "/api/review-cases/" + case_id
    case = client.get(case_path).json()
    assert case["pdf_file_id"] is None
    assert case["pdf_filename"] is None
    assert case["display_name"] == "Renamed HTML"
    assert client.get(case_path + "/chat-messages").json()["items"] == []

    edited = "<p>Saved from Human Loop</p>"
    saved = client.put(case_path + "/html", json={"html": edited})
    assert saved.status_code == 200, saved.text
    assert saved.json()["html_file_id"] != case["html_file_id"]
    assert client.post(original_path + "/review").json()["reviewCaseId"] == case_id
    (row,) = client.get("/api/library").json()["items"]
    assert row["reviewCaseId"] == case_id
    assert row["title"] == "Renamed HTML"
    assert row["contentType"] == "text/html"
    assert row["documentType"] == "report"
    assert row["intakeSource"] == "manual_upload"
    review_path = "/api/library/items/" + row["id"]
    assert client.get(review_path).json()["content"] == edited
    assert client.get(review_path + "/download").content == edited.encode()


def test_a_pdf_html_pair_preserves_editor_entry_and_blocks_unsafe_deletion(environment):
    client, app, _tools, _model = environment
    pdf_content, html_content = b"%PDF-1.4 local", b"<p>Local document</p>"
    result = upload(
        client,
        [
            ("source.pdf", pdf_content, "application/pdf"),
            ("source.html", html_content, "text/html"),
        ],
    )
    assert len(result["items"]) == 1
    case_id = result["reviewCaseId"]
    item = result["items"][0]
    assert item["id"] == "review:" + case_id
    assert item["source"] == "file" and item["sourceId"] == case_id
    assert item["intakeSource"] == "manual_upload"
    assert item["reviewCaseId"] == case_id and item["canDelete"] is False
    assert item["contentType"] == "application/vnd.lunar.review"
    assert item["filename"] == "source.html" and item["title"] == "source"
    assert item["size"] == len(pdf_content) + len(html_content)
    assert client.get("/api/library").json()["items"] == [item]
    assert client.get("/api/library/items/" + item["id"]).json()["content"] is None
    assert client.get("/api/library/items/" + item["id"] + "/download").content == html_content
    assert client.delete("/api/library/items/" + item["id"]).status_code == 409
    variants = {variant["contentType"]: variant for variant in item["files"]}
    assert set(variants) == {"application/pdf", "text/html"}
    for content_type, content in (("application/pdf", pdf_content), ("text/html", html_content)):
        variant = variants[content_type]
        assert variant["id"] == "file:" + variant["sourceId"]
        assert variant["size"] == len(content)
        assert client.delete("/api/library/items/" + variant["id"]).status_code == 409
        detail = client.get("/api/library/items/" + variant["id"])
        assert detail.status_code == 200, detail.text
        assert detail.json()["item"]["intakeSource"] == "manual_upload"
        assert detail.json()["content"] == (
            None if content_type == "application/pdf" else content.decode()
        )
        assert client.get("/api/library/items/" + variant["id"] + "/download").content == content
    assert client.get("/api/review-cases/" + case_id).status_code == 200
    pdf = variants["application/pdf"]
    assert app.state.documents.store.get_review_case(case_id)["pdf_file_id"] == pdf["sourceId"]


def test_reuploading_a_pair_reuses_its_case_without_reading_pdf_bytes_for_detail(
    environment, monkeypatch
):
    client, app, _tools, _model = environment
    entries = [
        ("source.pdf", b"%PDF-1.4 reusable", "application/pdf"),
        ("source.html", b"<p>Reusable document</p>", "text/html"),
    ]
    first = upload(client, entries)
    second = upload(client, entries)
    assert first["reviewCaseId"] == second["reviewCaseId"]
    assert client.get("/api/review-cases").json()["total"] == 1
    assert client.get("/api/library").json()["total"] == 1
    assert first["items"] == second["items"]
    item = first["items"][0]
    pdf = next(variant for variant in item["files"] if variant["contentType"] == "application/pdf")

    def forbidden(_identifier):
        raise AssertionError("Metadata details must not load the entire PDF")

    monkeypatch.setattr(app.state.documents.store, "file_path", forbidden)
    assert client.get("/api/library/items/" + pdf["id"]).json()["content"] is None
    assert client.get("/api/library/items/" + item["id"]).json()["content"] is None


def test_review_group_queries_match_its_title_and_both_variants_once(environment):
    client, _app, _tools, _model = environment
    result = upload(
        client,
        [
            ("Original Case.pdf", b"%PDF-1.4 searchable source", "application/pdf"),
            ("Rendered Document.html", b"<p>Searchable rendered document</p>", "text/html"),
        ],
    )
    group = result["items"][0]
    for query in (
        "Original Case",
        "Rendered Document.html",
        *(variant["sourceId"] for variant in group["files"]),
    ):
        response = client.get("/api/library", params={"source": "file", "q": query})
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 1, query
        assert response.json()["items"] == [group]
        assert response.json()["counts"] == {"file": 1, "reference": 0}


def test_multiple_files_and_invalid_files_do_not_silently_pair_or_discard_valid_materials(
    environment,
):
    client, _app, _tools, _model = environment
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
    assert client.get("/api/review-cases").json()["total"] == 0


def test_import_is_idempotent_and_snapshots_stay_available_when_tools_go_offline(environment):
    client, app, tools, model = environment
    old, _ = app.state.documents.store.save_file("old.html", "text/html", b"<p>Existing upload</p>")
    first = client.post("/api/library/import")
    assert first.status_code == 200, first.text
    assert first.json() == {"files": 1, "references": 2, "skippedSynthetic": 0, "warnings": []}
    items = client.get("/api/library", params={"source": "reference"}).json()["items"]
    assert len(items) == 2 and not any(item["synthetic"] for item in items)
    assert {item["intakeSource"] for item in items} == {"search_import"}
    file_route = "/api/library/items/file:" + old["id"]
    assert client.get(file_route).json()["item"]["intakeSource"] == "existing_sync"
    assert client.post("/api/library/import").json()["references"] == 0
    assert client.post("/api/library/import").json()["files"] == 0
    tools.offline = True
    for item in items:
        detail = client.get("/api/library/items/" + item["id"])
        assert detail.status_code == 200 and detail.json()["content"]
        assert detail.json()["item"]["intakeSource"] == "search_import"
        assert client.get("/api/library/items/" + item["id"] + "/download").status_code == 200
    again = client.post("/api/library/import").json()
    assert again["warnings"] and again["references"] == 0
    assert again["skippedSynthetic"] == 0
    assert client.get("/api/library").json()["counts"] == {"file": 1, "reference": 2}
    assert model.calls == 0


def test_existing_library_records_keep_unknown_intake_when_reused(environment):
    client, app, tools, _model = environment
    store = app.state.documents.store
    library = app.state.library
    filename, content = "legacy.html", b"<p>Already retained</p>"
    old, _ = store.save_file(filename, "text/html", content, retain=True)
    file_route = "/api/library/items/file:" + old["id"]
    assert client.post("/api/library/import").json()["references"] == 2
    with closing(library._connect()) as db, db:
        db.executescript(
            "ALTER TABLE library_files DROP COLUMN intake_source;"
            "ALTER TABLE review_cases DROP COLUMN intake_source;"
            "ALTER TABLE library_references DROP COLUMN intake_source;"
        )
    for _ in range(2):
        type(store)(store.data_dir, database=store.database)
        type(library)(store, tools)

    assert client.get(file_route).json()["item"]["intakeSource"] is None
    assert client.post("/api/library/import").json()["files"] == 0
    repeated_upload = upload(client, [(filename, content, "text/html")])
    assert repeated_upload["items"][0]["intakeSource"] is None

    tools.rows[0]["text"] = "Updated historical reference"
    tools.rows.append(reference("DEMO-C", "New source"))
    assert client.post("/api/library/import").json()["references"] == 2
    items = client.get("/api/library", params={"source": "reference"}).json()["items"]
    assert {item["sourceId"]: item["intakeSource"] for item in items} == {
        "DEMO-A": None,
        "DEMO-B": None,
        "DEMO-C": "search_import",
    }
    historic_reference = next(item for item in items if item["sourceId"] == "DEMO-A")
    detail = client.get("/api/library/items/" + historic_reference["id"]).json()
    assert detail["content"] == "Updated historical reference"
    assert detail["item"]["intakeSource"] is None


@pytest.mark.parametrize("failure", ["during_read", "version_changed"])
def test_interrupted_catalog_import_does_not_publish_a_partial_snapshot(environment, failure):
    client, _app, tools, _model = environment
    upload(client, [("retained.html", b"<p>Keep me</p>", "text/html")])
    if failure == "during_read":
        tools.fail_after = "DEMO-B"
    else:
        tools.changed = True
    result = client.post("/api/library/import")
    assert result.status_code == 200 and result.json()["warnings"]
    assert result.json()["references"] == 0
    assert result.json()["skippedSynthetic"] == 0
    state = client.get("/api/library").json()
    assert state["counts"] == {"file": 1, "reference": 0}
    assert client.get("/api/library/items/" + state["items"][0]["id"]).status_code == 200


def test_reference_refresh_reuses_identity_and_deletion_does_not_touch_source(environment):
    client, _app, tools, _model = environment
    client.post("/api/library/import")
    before = next(
        item for item in client.get("/api/library").json()["items"] if item["sourceId"] == "DEMO-A"
    )
    tools.rows[0]["text"] = "Updated controlled text"
    tools.fingerprint = "b" * 64
    assert client.post("/api/library/import").json()["references"] == 1
    detail = client.get("/api/library/items/" + before["id"]).json()
    assert detail["item"]["id"] == before["id"]
    assert detail["item"]["createdAt"] == before["createdAt"]
    assert detail["content"] == "Updated controlled text"
    assert client.delete("/api/library/items/" + before["id"]).status_code == 204
    assert client.get("/api/library/items/" + before["id"]).status_code == 404
    assert tools.rows[0]["text"] == "Updated controlled text"
    assert client.post("/api/library/import").json()["references"] == 1


def test_reference_database_failure_rolls_back_the_whole_import_batch(environment, monkeypatch):
    _client, app, tools, _model = environment
    library = app.state.library
    connect = library._connect
    calls = 0

    def failing_connection():
        db = connect()
        execute = db.execute

        def fail_second(statement, parameters=None):
            nonlocal calls
            if statement.startswith("INSERT INTO library_references"):
                calls += 1
                if calls == 2:
                    raise ValueError("Injected second reference failure")
            return execute(statement, parameters)

        db.execute = fail_second
        return db

    with monkeypatch.context() as context:
        context.setattr(library, "_connect", failing_connection)
        with pytest.raises(ValueError, match="second reference"):
            library._save_references(tools.rows, tools.fingerprint)
    with closing(connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM library_references").fetchone()[0] == 0


def test_chat_citations_are_excluded_from_data_bank_and_retain_original_links(environment):
    client, app, tools, model = environment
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
    response = client.post(
        f"/api/citations/documents/{uploaded['id']}/analyze",
        json={"revision": uploaded["revision"]},
    )
    assert response.status_code == 200, response.text
    exported = client.get(f"/api/citations/documents/{uploaded['id']}/export")
    assert exported.status_code == 200 and 'data-type="citation"' in exported.text
    original = client.get(f"/api/citations/documents/{uploaded['id']}")
    assert original.status_code == 200
    assert original.json()["conversationId"] == chat["id"]
    assert client.get("/api/legal/conversations/" + chat["id"]).status_code == 200
    assert app.state.documents.store.list_files() == []
    assert tools.calls == [] and model.calls == 1
    imported = client.post("/api/library/import")
    assert imported.status_code == 200
    assert imported.json() == {"files": 0, "references": 2, "skippedSynthetic": 0, "warnings": []}
    assert client.get("/api/library").json()["counts"] == {"file": 0, "reference": 2}
    assert client.get("/api/library", params={"q": "chat.html"}).json()["total"] == 0
    assert client.get("/api/library/items/" + identifier).status_code == 404
    assert client.get(f"/api/citations/documents/{uploaded['id']}/export").text == exported.text


def test_query_filters_pagination_and_malformed_ids_are_bounded(environment):
    client, _app, _tools, _model = environment
    upload(client, [("中文资料.html", b"<p>Library</p>", "text/html")])
    client.post("/api/library/import")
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
