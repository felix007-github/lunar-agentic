"""The existing authenticated chat and SSE interfaces expose unified library RAG."""

import json
from uuid import uuid4

from lunar_api.app import create_app
from lunar_api.config import Settings
from tests.database import TestClient, database_for
from tests.library.test_data_bank_contract_chat import register, upload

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
