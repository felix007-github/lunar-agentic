"""Exercise general Data Bank listing through the authenticated chat API."""

import json
from uuid import uuid4

import pytest

from lunar_api.app import create_app
from lunar_api.config import Settings
from tests.database import TestClient, database_for
from tests.library.test_data_bank_contract_chat import register, upload

COMPANY = "lunar科技公司"
ENTITY = "栖原软件工作室"
LIST_QUESTION = f"{ENTITY} 有和他相关的都列出来"
CONTRACT_QUESTION = f"我方和{ENTITY}的合同服务价款是什么？"
PRICE = "本合同服务价款为人民币十万元。"


class EntityModel:
    endpoint = "https://model.example.test"

    def __init__(self, has_company):
        self.has_company = has_company
        self.answer_item_ids = []

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        payload = json.loads(messages[-1]["content"])
        if "message" in payload:
            assert payload["dataBankMaterials"] is True
            if payload["message"] == LIST_QUESTION and not self.has_company:
                return json.dumps({"mode": "library_lookup", "term": ENTITY})
            assert payload["message"] in (LIST_QUESTION, CONTRACT_QUESTION)
            # Simulate a planner still classifying the general request as a contract lookup.
            return json.dumps({"mode": "library_contract", "counterparty": ENTITY})

        assert payload["question"] == CONTRACT_QUESTION
        self.answer_item_ids.append(payload["contract"]["itemId"])
        evidence = payload["evidence"]
        parties = next(
            item["id"] for item in evidence if COMPANY in item["text"] and ENTITY in item["text"]
        )
        price = next(item["id"] for item in evidence if PRICE in item["text"])
        return json.dumps(
            {"partyCitationIds": [parties], "points": [{"text": PRICE, "citationIds": [price]}]},
            ensure_ascii=False,
        )


@pytest.mark.parametrize("company", [COMPANY, ""], ids=["contract-planner-fallback", "no-company"])
def test_entity_listing_matches_titles_and_body_across_document_types(tmp_path, company):
    model = EntityModel(bool(company))
    app = create_app(
        Settings(
            data_dir=tmp_path / "documents",
            env_file=None,
            environ={"DATA_BANK_COMPANY_NAME": company},
        ),
        overrides={
            "database": database_for(tmp_path / "database"),
            "search_provider": model,
        },
    )

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        owner = register(client, "owner")
        member = register(client, "member")
        contract = upload(
            client,
            owner,
            "开发工作协议",
            "contract",
            f"<p>甲方：{COMPANY}；乙方：{ENTITY}</p><p>{PRICE}</p>",
        )
        other_contract = upload(
            client, owner, "外部采购协议", "contract", f"<p>甲方：其他科技公司；乙方：{ENTITY}</p>"
        )
        report = upload(
            client,
            owner,
            "行业研究报告",
            "report",
            f"<h2>市场参与方</h2><p>{ENTITY}参与了市场调研。</p>",
        )
        case = upload(client, owner, "争议处理案例", "case", f"<p>案例材料提及{ENTITY}。</p>")
        title_match = upload(
            client, owner, f"{ENTITY}资料目录", "business", "<p>资料索引正文。</p>"
        )
        upload(client, owner, "无关材料", "report", "<p>另一家工作室发布年度报告。</p>")

        session = client.post("/api/legal/conversations", json={}, headers=member)
        assert session.status_code == 200, session.text
        payload = {
            "conversationId": session.json()["id"],
            "requestId": str(uuid4()),
            "message": LIST_QUESTION,
        }
        response = client.post("/api/legal/chat", json=payload, headers=member)
        assert response.status_code == 200, response.text
        result = response.json()["result"]
        assert result["kind"] == "library_lookup"
        assert result["total"] == 5
        sources = {source["itemId"]: source for source in result["sources"]}
        assert set(sources) == {contract, other_contract, report, case, title_match}
        assert sources[report]["documentType"] == "report"
        assert sources[case]["documentType"] == "case"
        assert sources[report]["section"] == "市场参与方"
        assert ENTITY in sources[report]["text"]
        assert sources[report]["location"]["matchCount"] == 1
        assert sources[title_match]["match"] == "name"
        assert not model.answer_item_ids

        saved = client.get(f"/api/legal/chat/requests/{payload['requestId']}", headers=member)
        assert saved.status_code == 200, saved.text
        assert saved.json()["messages"][-1]["sources"] == result["sources"]

        if company:
            request_id = str(uuid4())
            response = client.post(
                "/api/legal/chat",
                json={**payload, "requestId": request_id, "message": CONTRACT_QUESTION},
                headers=member,
            )
            assert response.status_code == 200, response.text
            result = response.json()["result"]
            assert result["kind"] == "library_contract"
            assert model.answer_item_ids == [contract]
            assert {source["itemId"] for source in result["sources"]} == {contract}
