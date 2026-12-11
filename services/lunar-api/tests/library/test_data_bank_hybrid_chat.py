"""The existing authenticated chat and SSE interfaces expose unified library RAG."""

import json
from uuid import uuid4

from lunar_api.app import create_app
from lunar_api.config import Settings
from tests.database import TestClient, database_for
from tests.library.test_data_bank_contract_chat import register, upload

QUESTION = "综合资料库，生产变更需要哪些审批和回滚准备？"
APPROVAL = "生产变更必须由技术负责人复核并由值班经理批准。"
ROLLBACK = "生产变更前应准备回滚脚本并完成预演。"


class LibraryModel:
    endpoint = "https://model.example.test"

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        payload = json.loads(messages[-1]["content"])
        if "message" in payload:
            assert payload["dataBankMaterials"] is True
            return json.dumps({"mode": "library_qa"})
        assert payload["question"] == QUESTION
        assert "私有附件的秘密99999" not in str(payload)
        citations = []
        for quote in (APPROVAL, ROLLBACK):
            hit = next(hit for hit in payload["evidence"] if quote in hit["text"])
            citations.append({"chunkId": hit["chunkId"], "quote": quote})
        return json.dumps(
            {"answer": APPROVAL + ROLLBACK, "citations": citations}, ensure_ascii=False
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
            client, reader, "生产回滚流程", "report", f"<h2>准备</h2><p>{ROLLBACK}</p>"
        )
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
            response = client.post(
                "/api/legal/chat",
                headers=headers,
                json={
                    "conversationId": conversation["id"],
                    "requestId": str(uuid4()),
                    "message": QUESTION,
                },
            )
            assert response.status_code == 200, response.text
            if stream:
                packets = response.text.replace("\r\n", "\n").split("\n\n")
                packet = next(packet for packet in packets if packet.startswith("event: done\n"))
                value = json.loads(packet.split("data: ", 1)[1])
            else:
                value = response.json()
            result = value["result"]
            assert result["kind"] == "library_document"
            assert result["retrieval"]["mode"] == "lexical"
            assert {source["itemId"] for source in result["sources"]} == {approval, rollback}
            assert all(source.get("location") for source in result["sources"])
            assert result["trace"][-1]["kind"] == "library_qa"
            saved = client.get(
                f"/api/legal/conversations/{conversation['id']}", headers=reader
            ).json()
            assert saved["messages"][-1]["sources"] == result["sources"]
            assert saved["messages"][-1]["kind"] == "library_document"
