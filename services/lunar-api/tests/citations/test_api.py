"""Public HTML attachment uploads, legacy preview and conversation links."""

import pytest

from lunar_api.common.citation_html import index_html
from lunar_api.config import Settings
from tests.database import TestClient
from tests.factories import create_app

CASE = "Example v. Sample, 123 Test 456 (2026)"
STATUTE = "《示例法》第十二条"
SOURCE = f"""<!doctype html><html><head><style>p{{color:navy}}</style></head>
<body><h1>示例材料</h1><p>See <em>Example v. Sample</em>, 123 Test 456 (2026).</p>
<p>另参见{STATUTE}。</p><p>Normal text.</p></body></html>"""
ORIGIN = {"Origin": "http://127.0.0.1:5100"}


def client_for(directory):
    app = create_app(Settings(data_dir=directory, environ={}, env_file=None))
    return TestClient(app, base_url="http://127.0.0.1:8000", headers=ORIGIN)


def upload(client, *, conversation_id=None, instruction="", filename="sample.html"):
    response = client.post(
        "/api/citations/documents",
        files={"file": (filename, SOURCE.encode(), "text/html")},
        data={"conversationId": conversation_id, "instruction": instruction}
        if conversation_id
        else {},
    )
    assert response.status_code == 201, response.text
    return response.json()


def seed_historical_annotation(repository, identifier, quote, kind, *, pending=False):
    with repository.transaction() as db:
        value = repository.load(db, identifier)
        block = next(block for block in index_html(value["html"]).blocks if quote in block.text)
        start = block.text.index(quote)
        candidate = {
            "id": "a" * 32,
            "blockId": block.id,
            "start": start,
            "end": start + len(quote),
            "quote": quote,
            "kind": kind,
            "status": "pending" if pending else "accepted",
        }
        value.update(
            candidates=[candidate],
            resultMode="manual" if pending else "automatic",
            analysisStatus="completed",
            analysisMessage="已生成 1 处引用标注，可查看或下载 HTML。",
        )
        repository.save(db, value)
    return candidate


def test_deleting_chat_preserves_uploaded_file_and_allows_new_conversation(tmp_path):
    with client_for(tmp_path) as client:
        chat = client.post("/api/legal/conversations", json={}).json()
        uploaded = upload(client, conversation_id=chat["id"])
        identifier = uploaded["id"]
        route = f"/api/citations/documents/{identifier}"
        deleted = client.delete("/api/legal/conversations/" + chat["id"])
        assert deleted.status_code == 200, deleted.text
        assert client.get("/api/legal/conversations/" + chat["id"]).status_code == 404
        assert client.get(route).json()["conversationId"] is None
        assert "Normal text." in client.get(route + "/export").text
        reopened = client.post(route + "/conversation", json={})
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["id"] != chat["id"]
        assert reopened.json()["messages"][0]["citationDocumentId"] == identifier


@pytest.mark.parametrize("create_from_html", [False, True], ids=["ordinary", "uploaded-html"])
def test_workspace_can_create_its_101st_conversation(tmp_path, create_from_html):
    with client_for(tmp_path) as client:
        repository = client.app.state.search.repository
        previous_ids = {repository.create_conversation()["id"] for _ in range(100)}
        assert len(previous_ids) == 100

        if create_from_html:
            document = upload(client)
            assert document["conversationId"] is None
            document_url = f"/api/citations/documents/{document['id']}"
            response = client.post(document_url + "/conversation", json={})
        else:
            response = client.post("/api/legal/conversations", json={})

        assert response.status_code == 200, response.text
        chat = response.json()
        assert chat["id"] not in previous_ids
        assert client.get(f"/api/legal/conversations/{chat['id']}").json() == chat
        if create_from_html:
            assert [message["kind"] for message in chat["messages"]] == [
                "citation_upload",
                "citation_task",
            ]
            assert all(
                message["citationDocumentId"] == document["id"] for message in chat["messages"]
            )
            assert client.get(document_url).json()["conversationId"] == chat["id"]
        else:
            assert chat["messages"] == []
        state = client.get("/api/legal/state")
        assert state.status_code == 200, state.text
        ids = [item["id"] for item in state.json()["conversations"]]
        assert len(ids) == 101
        assert set(ids) == previous_ids | {chat["id"]}


def test_attachment_and_history_survive_restart_and_repeat_linking(tmp_path):
    with client_for(tmp_path) as client:
        chat = client.post("/api/legal/conversations", json={}).json()
        other = client.post("/api/legal/conversations", json={}).json()
        instruction = "请保留原文格式"
        value = upload(
            client, conversation_id=chat["id"], instruction=instruction, filename="chat.html"
        )
        document_id = value["id"]
        route = f"/api/citations/documents/{document_id}"
        assert value["conversationId"] == chat["id"]
        assert value["counts"] == {"pending": 0, "accepted": 0, "rejected": 0}
        assert "Normal text." in value["previewHtml"]
        assert "analysisStatus" not in value
        saved = client.get("/api/legal/conversations/" + chat["id"]).json()
        assert [m["kind"] for m in saved["messages"]] == ["citation_upload", "citation_task"]
        assert saved["messages"][0]["citationFilename"] == "chat.html"
        assert saved["messages"][0]["content"] == instruction
        assert client.get("/api/legal/conversations/" + other["id"]).json()["messages"] == []
        for _ in range(2):
            linked = client.post(route + "/conversation", json={})
            assert linked.status_code == 200, linked.text
            assert linked.json() == saved
        assert client.get(route + "/export").status_code == 200
    with client_for(tmp_path) as client:
        restored = client.get("/api/legal/conversations/" + chat["id"]).json()
        assert restored["messages"] == saved["messages"]
        assert client.get(route).json() == value


def test_summary_upload_and_read_do_not_render_preview(tmp_path, monkeypatch):
    def unexpected_preview(_html, _candidates):
        pytest.fail("Metadata requests must not render a document preview")

    monkeypatch.setattr("lunar_api.api.citations.routes.preview_html", unexpected_preview)
    with client_for(tmp_path) as client:
        response = client.post(
            "/api/citations/documents?include_preview=false",
            files={"file": ("summary.html", SOURCE.encode(), "text/html")},
        )
        assert response.status_code == 201, response.text
        uploaded = response.json()
        assert uploaded["counts"] == {"pending": 0, "accepted": 0, "rejected": 0}
        assert not {"previewHtml", "html", "candidates"}.intersection(uploaded)
        saved = client.get(f"/api/citations/documents/{uploaded['id']}?include_preview=false")
        assert saved.status_code == 200
        assert saved.json() == uploaded


@pytest.mark.parametrize("pending", [False, True], ids=["automatic", "legacy-pending"])
def test_historical_annotation_is_preserved_through_preview_export_and_restart(tmp_path, pending):
    with client_for(tmp_path) as client:
        value = upload(client)
        identifier = value["id"]
        candidate = seed_historical_annotation(
            client.app.state.citations, identifier, CASE, "case", pending=pending
        )
        stored = client.app.state.citations.get(identifier)
    with client_for(tmp_path) as client:
        route = f"/api/citations/documents/{identifier}"
        cached = client.get(route).json()
        assert cached["candidates"] == [candidate | {"status": "accepted"}]
        assert cached["counts"] == {"pending": 0, "accepted": 1, "rejected": 0}
        metadata = client.get(route + "?include_preview=false").json()
        assert metadata["counts"] == cached["counts"]
        assert metadata["analysisStatus"] == "completed"
        assert "previewHtml" not in metadata
        signature = f'data-citation-id="{candidate["id"]}"'
        assert signature in cached["previewHtml"]
        exported = client.get(route + "/export")
        assert exported.status_code == 200, exported.text
        assert "attachment;" in exported.headers["content-disposition"]
        assert signature in exported.text and "<em>" in exported.text and STATUTE in exported.text
        assert client.app.state.citations.get(identifier) == stored


def test_upload_rejects_missing_chat_and_accepts_long_history(tmp_path):
    with client_for(tmp_path) as client:
        response = client.post(
            "/api/citations/documents",
            files={"file": ("chat.html", SOURCE.encode(), "text/html")},
            data={"conversationId": "missing"},
        )
        assert response.status_code == 404
        with client.app.state.citations.transaction() as db:
            assert db.execute("SELECT COUNT(*) FROM citation_documents").fetchone()[0] == 0
        repository = client.app.state.search.repository
        chat = repository.create_conversation()
        for number in range(50):
            repository.attach_citation(chat["id"], str(number), "existing.html")
        value = upload(client, conversation_id=chat["id"], filename="chat.html")
        assert value["conversationId"] == chat["id"]
        saved = repository.conversation(chat["id"])
        assert len(saved["messages"]) == 102
        assert saved["messages"][-1]["citationDocumentId"] == value["id"]


def test_origin_upload_limits_and_retired_recognition_routes(tmp_path):
    with client_for(tmp_path) as client:
        assert (
            client.post(
                "/api/citations/documents",
                files={"file": ("a.html", b"<p>test</p>")},
                headers={"Origin": "http://127.0.0.1:4317"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/citations/documents", files={"file": ("a.pdf", b"<p>test</p>")}
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/citations/documents",
                files={"file": ("a.html", b"x" * (2 * 1024 * 1024 + 1))},
            ).status_code
            == 413
        )
        value = upload(client)
        paths = client.get("/openapi.json").json()["paths"]
        assert "get" not in paths["/api/citations/documents"]
        assert "/api/citations/documents/{identifier}/analyze" not in paths
        assert client.get("/api/citations/documents/missing").status_code == 404
        assert client.get("/api/citations/documents/" + value["id"]).status_code == 200
