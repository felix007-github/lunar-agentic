"""Exercise attachment context and archived user requirements through the platform API."""

import json
import logging
from uuid import uuid4

from tests.database import TestClient

from lunar_api.common.execution_log import LOGGER_NAME
from lunar_api.config import Settings

from tests.factories import create_app

ORIGIN = {"Origin": "http://127.0.0.1:5100"}
REQUIREMENT = "后续文档回答第一行都写 ARCHIVE-731，然后用英文回答。"


class DocumentModel:
    endpoint = "https://example.test"

    def __init__(self):
        self.planner = None
        self.reads = []
        self.questions = []

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        payload = json.loads(messages[-1]["content"])
        if "message" in payload:
            self.planner = payload
            plan = (
                {"mode": "document"}
                if "全文" in payload["message"] or "概括一下 HTML" in payload["message"]
                else {"mode": "reply", "content": "收到。"}
            )
            if "沿用上一份" in payload["message"] or "概括一下 HTML" in payload["message"]:
                plan["usePreviousAttachment"] = True
            if "memoryCandidates" in payload:
                plan["remember"] = [
                    item["id"]
                    for item in payload["memoryCandidates"]
                    if item["content"] == REQUIREMENT
                ]
            return json.dumps(plan)
        if "片段" in messages[0]["content"] and "负责摘录" in messages[0]["content"]:
            self.reads.append(payload["document"])
            return json.dumps({"notes": payload["document"][:120]})
        self.reads.append(payload.get("document", ""))
        self.questions.append(payload["question"])
        if payload["filename"] == "other.html":
            return json.dumps({"content": "独立附件", "blockIds": ["b000001"]})
        remembered = [item["content"] for item in payload.get("remembered", [])]
        content = (
            "ARCHIVE-731\nThere were 76 records."
            if REQUIREMENT in remembered
            else "76 份会议纪要。"
        )
        return json.dumps({"content": content, "blockIds": ["b000002"]})


def test_document_and_memory_survive_restart(tmp_path, caplog):
    settings = Settings(
        data_dir=tmp_path,
        environ={},
        env_file=None,
    )
    model = DocumentModel()

    def client():
        app = create_app(settings, overrides={"search_provider": model})
        return TestClient(app, base_url="http://127.0.0.1:8000", headers=ORIGIN)

    def send(api, chat, message, **fields):
        response = api.post(
            "/api/legal/chat",
            json={
                "conversationId": chat,
                "message": message,
                "requestId": str(uuid4()),
                **fields,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["result"]

    def upload(api, chat, name, html):
        response = api.post(
            "/api/citations/documents",
            files={
                "file": (name, html.encode(), "text/html"),
            },
            data={"conversationId": chat},
        )
        assert response.status_code == 201, response.text
        return response.json()

    with client() as api:
        chat = api.post("/api/legal/conversations", json={}).json()["id"]
        html = (
            '<h1>档案</h1><p>会议纪要 76 份，参见 <span data-type="citation">Archive Act</span>。</p>'
            + "<p>中间段落。"
            + "正文" * 8000
            + "</p><p>末尾段落。</p>"
        )
        first = upload(api, chat, "minutes.html", html)
        assert send(api, chat, "读全文")["attachmentContext"]["id"] == first["id"]
        assert len(model.reads) >= 3
        assert any("Archive Act" in chunk for chunk in model.reads)
        assert any("末尾段落" in chunk for chunk in model.reads)
        requirement = send(api, chat, REQUIREMENT)
        for number in range(8):
            send(api, chat, f"连通测试 {number}。")

        first_upload_count = len(model.reads)
        second = upload(api, chat, "other.html", "<h1>独立附件</h1>")
        assert "多份 HTML" in send(api, chat, "读全文")["text"]
        assert len(model.reads) == first_upload_count
        assert (
            send(api, chat, "读全文", attachmentId=second["id"])["attachmentContext"]["id"]
            == second["id"]
        )
        assert send(api, chat, "沿用上一份文件，读全文")["attachmentContext"]["id"] == second["id"]
        read_count = len(model.reads)
        question = "换个问题：请概括一下 HTML 的主要内容。"
        ambiguous = send(api, chat, question)
        assert not model.planner.get("previousAttachment")
        assert ambiguous["kind"] == "reply"
        assert "多份 HTML" in ambiguous["text"]
        assert "1. minutes.html\n2. other.html" in ambiguous["text"]
        clarification = {
            "questionMessageId": "user:" + ambiguous["id"],
            "options": [
                {"id": first["id"], "filename": "minutes.html"},
                {"id": second["id"], "filename": "other.html"},
            ],
        }
        assert ambiguous["attachmentClarification"] == clarification
        assert len(model.reads) == read_count
        other = api.post("/api/legal/conversations", json={}).json()["id"]
        denied = api.post(
            "/api/legal/chat",
            json={
                "conversationId": other,
                "message": "读全文",
                "requestId": str(uuid4()),
                "attachmentId": first["id"],
            },
        )
        assert denied.status_code == 404

    with client() as api:
        invalid = send(api, chat, "第三份")
        assert invalid["kind"] == "reply"
        assert invalid["attachmentClarification"] == clarification
        assert len(model.reads) == read_count
        stale = api.post(
            "/api/legal/chat",
            json={
                "conversationId": chat,
                "message": "第2份",
                "requestId": str(uuid4()),
                "clarificationRequestId": ambiguous["id"],
            },
        )
        assert stale.status_code == 409
        assert len(model.reads) == read_count
        with caplog.at_level(logging.INFO, logger=LOGGER_NAME):
            chosen = send(api, chat, "第2份", clarificationRequestId=invalid["id"])
        assert chosen["attachmentContext"]["id"] == second["id"]
        messages = [item.getMessage() for item in caplog.records if item.name == LOGGER_NAME]
        metadata = [json.loads(line) for line in messages if chosen["id"] in line]
        assert [item["event"] for item in metadata] == [
            "request.started",
            "step.finished",
            "step.finished",
            "request.finished",
        ]
        assert metadata[1]["step"] == "resolve_attachment"
        assert metadata[1]["documentId"] == second["id"]
        assert metadata[2]["step"] == "read_attachment"
        assert metadata[2]["blockIds"] == ["b000001"]
        for private in (question, second["filename"], chosen["text"].splitlines()[-1]):
            assert private not in str(metadata)
        assert chosen["trace"][0]["input"] == {
            "index": 2,
            "questionMessageId": "user:" + ambiguous["id"],
        }
        assert model.questions[-1] == question
        saved = api.get("/api/legal/conversations/" + chat).json()
        assert saved["messages"][-2]["content"] == "第2份"
        assert saved["messages"][-2]["clarificationRequestId"] == invalid["id"]
        assert (
            send(api, chat, "第2份", requestId=chosen["id"], clarificationRequestId=invalid["id"])
            == chosen
        )
        assert "attachmentContext" not in send(api, chat, "第二份")
        result = send(api, chat, "读 minutes.html 全文，会议纪要的数量是多少？")
        assert result["text"] == "ARCHIVE-731\nThere were 76 records."
        assert result["attachmentContext"] == {
            "id": first["id"],
            "filename": "minutes.html",
            "revision": first["revision"],
            "blockIds": ["b000002"],
        }
        assert all(REQUIREMENT != item["content"] for item in model.planner["history"])
        assert {
            "id": "user:" + requirement["id"],
            "role": "user",
            "content": REQUIREMENT,
        } in model.planner["remembered"]
        saved = api.get("/api/legal/conversations/" + chat).json()
        assert saved["messages"][-1]["attachmentContext"] == result["attachmentContext"]
        pending = send(api, chat, question)
        assert pending["attachmentClarification"]
        resumed = send(api, chat, "第二份", attachmentId=first["id"])
        assert resumed["attachmentContext"]["id"] == second["id"]
        assert model.questions[-1] == question
