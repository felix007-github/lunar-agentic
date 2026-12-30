"""The existing authenticated chat and SSE interfaces expose unified library RAG."""

import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from lunar_api.app import create_app
from lunar_api.common.errors import ServiceError
from lunar_api.common.execution_log import LOGGER_NAME
from lunar_api.config import Settings
from tests.database import TestClient, database_for
from tests.library.test_data_bank_contract_chat import register, upload
from tests.library.test_risk_dashboard import text_pdf

QUESTION = "综合资料库，生产变更需要哪些审批和回滚准备？"
APPROVAL = "生产变更必须由技术负责人复核并由值班经理批准。"
ROLLBACK = "Prepare and rehearse a rollback script before deploying any production change."


class LibraryModel:
    endpoint = "https://model.example.test"

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        payload = json.loads(messages[-1]["content"])
        if "message" in payload:
            assert payload["dataBankMaterials"] is True
            return json.dumps(
                {"mode": "library_qa", "searchTerms": ["rollback script", "service restoration"]}
            )
        assert payload["question"] == QUESTION
        assert "私有附件的秘密99999" not in str(payload)
        citations = []
        for quote in (APPROVAL, ROLLBACK):
            hit = next(hit for hit in payload["evidence"] if quote in hit["text"])
            citations.append({"chunkId": hit["chunkId"], "quote": quote})
        return json.dumps(
            {"answer": APPROVAL + "还应在发布前准备并演练回滚脚本。", "citations": citations},
            ensure_ascii=False,
        )


def test_authenticated_cross_document_qa_preserves_sources_history_and_sse(tmp_path):
    app = create_app(
        Settings(data_dir=tmp_path / "files", env_file=None, environ={}),
        overrides={
            "database": database_for(tmp_path / "database"),
            "search_provider": LibraryModel(),
        },
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        owner, reader = register(client, "owner"), register(client, "reader")
        approval = upload(
            client, owner, "生产变更要求", "business", f"<h2>审批</h2><p>{APPROVAL}</p>"
        )
        rollback = upload(
            client,
            reader,
            "Service Restoration Playbook",
            "report",
            f"<h2>Preparation</h2><p>{ROLLBACK}</p>",
        )
        upload(client, owner, "仓储登记", "business", "<p>物流货物按库位分区码放。</p>")
        catalog = app.state.shared_library
        root_owner = next(
            user
            for user in catalog._owners()
            if user["storage_prefix"] == catalog.database.schema_prefix
        )
        catalog._library_for(root_owner).documents.save_file(
            "private.html",
            "text/html",
            "<p>生产变更的私有附件的秘密99999。</p>".encode(),
        )
        assert client.get("/api/library/items").status_code == 401
        for stream in (False, True):
            conversation = client.post("/api/legal/conversations", json={}, headers=reader).json()
            headers = {**reader, **({"Accept": "text/event-stream"} if stream else {})}
            request_id = str(uuid4())
            payload = {
                "conversationId": conversation["id"],
                "requestId": request_id,
                "message": QUESTION,
            }
            response = client.post("/api/legal/chat", headers=headers, json=payload)
            assert response.status_code == 200, response.text
            if stream:
                packets = response.text.replace("\r\n", "\n").split("\n\n")
                packet = next(packet for packet in packets if packet.startswith("event: done\n"))
                receipt = json.loads(packet.split("data: ", 1)[1])
                assert {key: receipt[key] for key in ("conversationId", "requestId", "cached")} == {
                    "conversationId": conversation["id"],
                    "requestId": request_id,
                    "cached": False,
                }
                response = client.post("/api/legal/chat", headers=reader, json=payload)
                assert response.status_code == 200, response.text
            value = response.json()
            assert value["cached"] is stream
            result = value["result"]
            assert result["kind"] == "library_document"
            assert result["retrieval"]["mode"] == "lexical"
            assert result["retrieval"]["documentCount"] == 2
            assert result["trace"][-1]["kind"] == "library_qa"
            saved = client.get(f"/api/legal/chat/requests/{request_id}", headers=reader)
            assert saved.status_code == 200, saved.text
            assert saved.json()["id"] == conversation["id"]
            answer = saved.json()["messages"][-1]
            if stream:
                assert receipt["assistantMessage"] == answer
            assert answer["kind"] == "library_document"
            assert answer["requestId"] == request_id
            assert {
                source["itemId"]: source["location"]["quote"] for source in answer["sources"]
            } == {
                approval: APPROVAL,
                rollback: ROLLBACK,
            }
            assert answer["sources"] == result["sources"]


def test_completed_retrieval_is_logged_when_answer_generation_fails(tmp_path, caplog):
    class FailingAnswerModel(LibraryModel):
        async def complete(self, messages):
            if "message" in json.loads(messages[-1]["content"]):
                return await super().complete(messages)
            raise ServiceError(502, "测试回答生成失败。")

    app = create_app(
        Settings(data_dir=tmp_path / "files", env_file=None, environ={}),
        overrides={
            "database": database_for(tmp_path / "database"),
            "search_provider": FailingAnswerModel(),
        },
    )
    request_id = str(uuid4())
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        owner = register(client, "owner")
        upload(client, owner, "生产变更要求", "business", f"<p>{APPROVAL}</p>")
        conversation = client.post("/api/legal/conversations", json={}, headers=owner).json()
        with caplog.at_level("INFO", logger=LOGGER_NAME):
            response = client.post(
                "/api/legal/chat",
                json={
                    "conversationId": conversation["id"],
                    "requestId": request_id,
                    "message": QUESTION,
                },
                headers=owner,
            )
        assert response.status_code == 502, response.text

    (finished,) = [
        event
        for record in caplog.records
        if record.name == LOGGER_NAME
        and (event := json.loads(record.getMessage()))["event"] == "request.finished"
        and event["requestId"] == request_id
    ]
    assert finished["status"] == "failed"
    assert finished["retrievalMode"] == "lexical"
    assert APPROVAL not in json.dumps(finished, ensure_ascii=False)


def image_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    picture = DecodedStreamObject()
    picture.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Image"),
            NameObject("/Width"): NumberObject(1),
            NameObject("/Height"): NumberObject(1),
            NameObject("/BitsPerComponent"): NumberObject(8),
            NameObject("/ColorSpace"): NameObject("/DeviceGray"),
        }
    )
    picture.set_data(b"\x80")
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/XObject"): DictionaryObject(
                {NameObject("/Photo"): writer._add_object(picture)}
            )
        }
    )
    contents = DecodedStreamObject()
    contents.set_data(b"q 612 0 0 792 0 0 cm /Photo Do Q")
    page.replace_contents(contents)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


def test_scoped_pdf_qa_cites_the_exact_current_page_and_skips_image_only_pdf(tmp_path):
    quote = "Signed delivery receipts must be retained for sixty days."
    selected_id = None
    model_inputs = []

    class PdfModel:
        endpoint = "https://model.example.test"

        def public(self):
            return {"configured": True}

        async def complete(self, messages):
            payload = json.loads(messages[-1]["content"])
            model_inputs.append(payload)
            hits = payload["evidence"]
            assert {hit["itemId"] for hit in hits} == {selected_id}
            assert all("page" not in hit and "pdfVersion" not in hit for hit in hits)
            evidence = next(hit for hit in hits if quote in hit["text"])
            return json.dumps(
                {
                    "answer": quote,
                    "citations": [{"chunkId": evidence["chunkId"], "quote": quote}],
                }
            )

    app = create_app(
        Settings(data_dir=tmp_path / "files", env_file=None, environ={}),
        overrides={
            "database": database_for(tmp_path / "db"),
            "search_provider": PdfModel(),
            "library_preindex_client": SimpleNamespace(
                call=AsyncMock(return_value={"status": "disabled"})
            ),
        },
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        owner = register(client, "pdf-owner")
        reader = register(client, "pdf-reader")

        def upload_pdf(filename, content):
            response = client.post(
                "/api/library/files",
                files={"files": (filename, content, "application/pdf")},
                data={"document_type": "report"},
                headers=owner,
            )
            assert response.status_code == 201, response.text
            return response.json()["items"][0]

        selected_bytes = text_pdf("Quarterly agenda for the delivery team.", quote)
        selected = upload_pdf("delivery.pdf", selected_bytes)
        selected_id = selected["id"]
        scan = upload_pdf("scan.pdf", image_pdf())
        other_id = upload(
            client,
            owner,
            "delivery",
            "report",
            "<p>Signed delivery receipts must be retained for ninety days.</p>",
        )
        conversation = client.post(
            "/api/legal/conversations", headers=reader, json={"libraryItemId": selected_id}
        )
        assert conversation.status_code == 200, conversation.text
        request_id = uuid4().hex
        question = {
            "conversationId": conversation.json()["id"],
            "requestId": request_id,
            "message": f"How long must signed delivery receipts be retained? See ID {other_id}.",
            "libraryItemId": selected_id,
        }
        response = client.post(
            "/api/legal/chat",
            headers={**reader, "Accept": "text/event-stream"},
            json=question,
        )
        assert response.status_code == 200, response.text
        packet = next(
            event for event in response.text.split("\n\n") if event.startswith("event: done\n")
        )
        answer = json.loads(packet.split("\ndata: ", 1)[1])["assistantMessage"]
        assert len(answer["sources"]) == 1, answer["summary"]
        (source,) = answer["sources"]
        assert source["itemId"] == selected_id
        assert source["text"] == quote and source["page"] == 2
        assert source["pdfVersion"] == selected["pdfVersion"]
        assert source["blockIds"] == ["p000002-1"]
        saved = client.get(f"/api/legal/chat/requests/{request_id}", headers=reader)
        assert saved.json()["messages"][-1]["sources"] == [source]
        assert (
            client.get(f"/api/legal/chat/requests/{request_id}", headers=owner).status_code == 404
        )
        original = client.get(
            f"/api/library/items/{selected_id}/download?inline=true", headers=reader
        )
        assert original.status_code == 200 and original.content == selected_bytes

        unreadable = client.post(
            "/api/legal/chat",
            headers=reader,
            json={**question, "requestId": uuid4().hex, "libraryItemId": scan["id"]},
        )
        assert unreadable.status_code == 200, unreadable.text
        result = unreadable.json()["result"]
        assert result["evaluation"]["abstained"] is True
        assert result["sources"] == []
        assert "没有可读取的正文" in result["summary"]["conclusion"]
        assert len(model_inputs) == 1
