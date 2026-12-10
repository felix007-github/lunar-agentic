import json

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from tests.database import TestClient
from tests.factories import create_app

CASE = "Example v. Sample, 123 Test 456 (2026)"
STATUTE = "《示例法》第十二条"
SOURCE = f"""<!doctype html><html><head><style>p{{color:navy}}</style></head>
<body><h1>示例材料</h1><p>See <em>Example v. Sample</em>, 123 Test 456 (2026).</p>
<p>另参见{STATUTE}。</p><p>Normal text.</p></body></html>"""
ORIGIN = {"Origin": "http://127.0.0.1:5100"}


class Model:
    def __init__(self, response=None, configured=True):
        self.calls = []
        self.response = response
        self.configured = configured

    def public(self):
        return {"configured": self.configured}

    async def complete(self, messages):
        self.calls.append(messages)
        if isinstance(self.response, Exception):
            raise self.response
        if self.response is not None:
            return self.response
        citations = []
        for block in json.loads(messages[-1]["content"])["blocks"]:
            for quote, kind in [(CASE, "case"), (STATUTE, "statute")]:
                count = block["text"].count(quote)
                for occurrence in range(count):
                    citations.append(
                        {
                            "blockId": block["id"],
                            "quote": quote,
                            "kind": kind,
                            "occurrence": occurrence,
                        }
                    )
        return json.dumps({"citations": citations}, ensure_ascii=False)


def application(directory, model):
    return create_app(
        Settings(
            data_dir=directory,
            environ={},
            env_file=None,
        ),
        overrides={"citation_provider": model},
    )


def upload(client, source=SOURCE, filename="sample.html"):
    response = client.post(
        "/api/citations/documents",
        files={"file": (filename, source.encode(), "text/html")},
        headers=ORIGIN,
    )
    assert response.status_code == 201, response.text
    return response.json()


def analyze(client, value):
    return client.post(
        f"/api/citations/documents/{value['id']}/analyze",
        json={"revision": value["revision"]},
        headers=ORIGIN,
    )


def test_deleting_chat_preserves_uploaded_file_and_allows_new_conversation(tmp_path):
    with TestClient(application(tmp_path, Model()), base_url="http://127.0.0.1:8000") as client:
        chat = client.post("/api/legal/conversations", json={}, headers=ORIGIN).json()
        uploaded = client.post(
            "/api/citations/documents",
            files={"file": ("sample.html", SOURCE.encode(), "text/html")},
            data={"conversationId": chat["id"]},
            headers=ORIGIN,
        )
        assert uploaded.status_code == 201, uploaded.text
        identifier = uploaded.json()["id"]
        deleted = client.delete("/api/legal/conversations/" + chat["id"], headers=ORIGIN)
        assert deleted.status_code == 200, deleted.text
        assert client.get("/api/legal/conversations/" + chat["id"]).status_code == 404
        assert client.get(f"/api/citations/documents/{identifier}").status_code == 200
        assert "Normal text." in client.get(f"/api/citations/documents/{identifier}/export").text
        reopened = client.post(
            f"/api/citations/documents/{identifier}/conversation", json={}, headers=ORIGIN
        )
        assert reopened.status_code == 200, reopened.text
        assert reopened.json()["id"] != chat["id"]
        assert reopened.json()["messages"][0]["citationDocumentId"] == identifier


def test_real_upload_auto_annotation_export_and_restart(tmp_path):
    model = Model()
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = upload(client)
        assert model.calls == []
        export_url = f"/api/citations/documents/{value['id']}/export"
        assert 'data-type="citation"' not in client.get(export_url).text
        value = analyze(client, value).json()
        assert value["analysisStatus"] == "completed"
        assert value["counts"] == {"pending": 0, "accepted": 2, "rejected": 0}
        assert len(model.calls) == 1
        exported = client.get(export_url)
        assert (
            exported.status_code == 200 and "attachment;" in exported.headers["content-disposition"]
        )
        assert "<em>" in exported.text and STATUTE in exported.text
        for candidate in value["candidates"]:
            assert f'data-citation-id="{candidate["id"]}"' in exported.text
        assert analyze(client, value).status_code == 409
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        assert client.get(export_url).text == exported.text
        assert len(model.calls) == 1


def test_html_attachment_and_result_belong_to_chat_and_survive_restart(tmp_path):
    model = Model()
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        chat = client.post("/api/legal/conversations", json={}, headers=ORIGIN).json()
        other = client.post("/api/legal/conversations", json={}, headers=ORIGIN).json()
        response = client.post(
            "/api/citations/documents",
            files={"file": ("chat.html", SOURCE.encode(), "text/html")},
            data={"conversationId": chat["id"], "instruction": "请识别原文的判例与法条"},
            headers=ORIGIN,
        )
        assert response.status_code == 201, response.text
        value = response.json()
        identifier = value["id"]
        assert value["conversationId"] == chat["id"]
        saved = client.get("/api/legal/conversations/" + chat["id"]).json()
        assert [m["kind"] for m in saved["messages"]] == ["citation_upload", "citation_task"]
        assert saved["messages"][0]["citationFilename"] == "chat.html"
        assert saved["messages"][0]["content"] == "请识别原文的判例与法条"
        value = analyze(client, value).json()
        assert json.loads(model.calls[0][-1]["content"])["instruction"] == "请识别原文的判例与法条"
        saved = client.get("/api/legal/conversations/" + chat["id"]).json()
        assert "已生成 2 处引用标注" in saved["messages"][1]["content"]
        assert client.get("/api/legal/conversations/" + other["id"]).json()["messages"] == []
        for _ in range(2):
            linked = client.post(
                f"/api/citations/documents/{identifier}/conversation", json={}, headers=ORIGIN
            ).json()
            assert linked["id"] == chat["id"] and len(linked["messages"]) == 2
        assert len(model.calls) == 1
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        restored = client.get("/api/legal/conversations/" + chat["id"]).json()
        assert restored["messages"] == saved["messages"]
        assert (
            client.get(f"/api/citations/documents/{identifier}").json()["counts"]["accepted"] == 2
        )
        assert len(model.calls) == 1


def test_legacy_document_opens_in_one_chat_without_reanalysis(tmp_path):
    model = Model()
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = analyze(client, upload(client)).json()
        endpoint = f"/api/citations/documents/{value['id']}/conversation"
        first = client.post(endpoint, json={}, headers=ORIGIN).json()
        second = client.post(endpoint, json={}, headers=ORIGIN).json()
        assert first["id"] == second["id"]
        assert len(second["messages"]) == 2
        assert "已生成 2 处引用标注" in second["messages"][1]["content"]
        assert len(model.calls) == 1


def test_upload_rejects_missing_chat_and_accepts_long_history(tmp_path):
    with TestClient(application(tmp_path, Model()), base_url="http://127.0.0.1:8000") as client:
        response = client.post(
            "/api/citations/documents",
            files={"file": ("chat.html", SOURCE.encode(), "text/html")},
            data={"conversationId": "missing"},
            headers=ORIGIN,
        )
        assert response.status_code == 404
        assert client.get("/api/citations/documents").json()["items"] == []
        repository = client.app.state.search.repository
        chat = repository.create_conversation()
        for number in range(50):
            repository.attach_citation(chat["id"], str(number), "existing.html")
        response = client.post(
            "/api/citations/documents",
            files={"file": ("chat.html", SOURCE.encode(), "text/html")},
            data={"conversationId": chat["id"]},
            headers=ORIGIN,
        )
        assert response.status_code == 201
        assert response.json()["conversationId"] == chat["id"]
        saved = repository.conversation(chat["id"])
        assert len(saved["messages"]) == 102
        assert saved["messages"][-1]["citationDocumentId"] == response.json()["id"]


def test_stale_analysis_revision_does_not_run_model(tmp_path):
    model = Model()
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = upload(client)
        stale = {**value, "revision": value["revision"] - 1}
        assert analyze(client, stale).status_code == 409
        assert model.calls == []
        assert client.get("/api/citations/documents/" + value["id"]).json() == value


def test_legacy_pending_results_become_downloadable_once_without_model_calls(tmp_path):
    model = Model()
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = analyze(client, upload(client)).json()
        repository = client.app.state.citations.repository
        chat = client.app.state.search.repository.attach_citation(
            None, value["id"], value["filename"]
        )

        def legacy(item):
            item.pop("resultMode")
            item["conversationId"] = chat["id"]
            item["candidates"][0]["status"] = "rejected"
            item["candidates"][1]["status"] = "pending"

        old = repository.update(value["id"], legacy)
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = client.get("/api/citations/documents/" + value["id"]).json()
        assert value["counts"] == {"pending": 0, "accepted": 1, "rejected": 1}
        assert value["revision"] == old["revision"] + 1
        assert client.app.state.citations.repository.get(value["id"])["html"] == old["html"]
        saved = client.get("/api/legal/conversations/" + chat["id"]).json()
        assert "已生成 1 处引用标注" in saved["messages"][1]["content"]
        exported = client.get(f"/api/citations/documents/{value['id']}/export").text
        assert f'data-citation-id="{value["candidates"][0]["id"]}"' not in exported
        assert f'data-citation-id="{value["candidates"][1]["id"]}"' in exported
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        assert client.get("/api/citations/documents/" + value["id"]).json() == value
        assert len(model.calls) == 1


@pytest.mark.parametrize(
    "response",
    [
        "not json",
        '{"citations":null}',
        '{"citations":[{"blockId":"invented","quote":"Invented","kind":"case","occurrence":0}]}',
        ServiceError(502, "受控模型失败"),
    ],
)
def test_failed_analysis_does_not_write_partial_candidates(tmp_path, response):
    model = Model(response)
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = upload(client)
        result = analyze(client, value)
        assert result.status_code == 502
        current = client.get("/api/citations/documents/" + value["id"]).json()
        assert current["analysisStatus"] == "failed"
        assert current["candidates"] == []
        model.response = None
        assert analyze(client, current).status_code == 200


def test_window_overlap_deduplicates_the_same_source_citation(tmp_path):
    model = Model()
    source = "<p>" + "x " * 4250 + CASE + " y" * 4250 + "</p>"
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = analyze(client, upload(client, source)).json()
        assert value["analysisStatus"] == "completed"
        assert len(model.calls) > 1
        assert [c["quote"] for c in value["candidates"]] == [CASE]


def test_later_window_failure_does_not_publish_earlier_candidates(tmp_path):
    class LaterFailure(Model):
        async def complete(self, messages):
            if self.calls:
                raise ServiceError(502, "第二段识别失败")
            return await super().complete(messages)

    model = LaterFailure()
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        value = upload(client, "<p>" + CASE + " x" * 9000 + "</p>")
        assert analyze(client, value).status_code == 502
        current = client.get("/api/citations/documents/" + value["id"]).json()
        assert current["progress"]["completed"] == 1
        assert current["analysisStatus"] == "failed" and current["candidates"] == []


def test_interrupted_analysis_can_be_retried_without_automatic_model_calls(tmp_path):
    model = Model()
    app = application(tmp_path, model)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        value = upload(client)
        app.state.citations.repository.update(
            value["id"], lambda item: item.update(analysisStatus="running", analysisToken="old")
        )
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        restored = client.get("/api/citations/documents/" + value["id"]).json()
        assert restored["analysisStatus"] == "interrupted" and model.calls == []
        assert analyze(client, restored).status_code == 200


def test_origin_upload_limits_and_unconfigured_model(tmp_path):
    model = Model(configured=False)
    with TestClient(application(tmp_path, model), base_url="http://127.0.0.1:8000") as client:
        assert (
            client.post(
                "/api/citations/documents", files={"file": ("a.html", b"<p>test</p>")}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/citations/documents",
                files={"file": ("a.pdf", b"<p>test</p>")},
                headers=ORIGIN,
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/citations/documents",
                files={"file": ("a.html", b"x" * (2 * 1024 * 1024 + 1))},
                headers=ORIGIN,
            ).status_code
            == 413
        )
        value = upload(client)
        assert analyze(client, value).status_code == 503
        assert model.calls == []
        assert client.get("/api/citations/documents/missing").status_code == 404
