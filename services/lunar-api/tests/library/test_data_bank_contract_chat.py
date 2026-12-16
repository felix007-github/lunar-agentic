"""Exercise Data Bank contract retrieval and evidence through the authenticated chat API."""

import json
import re
from contextlib import closing
from uuid import uuid4

from lunar_api.app import create_app
from lunar_api.config import Settings
from lunar_api.repositories.library.contract_index import _search_key
from lunar_api.services.auth.service import SESSION_COOKIE
from tests.database import TestClient, database_for

ORIGIN = "http://127.0.0.1:5100"
COUNTERPARTY = "拾光数字工坊"
QUESTION = "和拾光数字工坊的合同，服务价款和付款节点是什么"
PRICE = "本合同服务总价为人民币120000元，含税。"
PAYMENTS = "合同签订后7日内支付30%，最终验收合格后10个工作日内支付70%。"
AMOUNT = "二十四万元"


class ContractModel:
    endpoint = "https://model.example.test"

    def __init__(self):
        self.lookups = 0
        self.answers = []

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        payload = json.loads(messages[-1]["content"])
        if "message" in payload:
            assert payload["message"] == QUESTION
            self.lookups += 1
            return json.dumps({"mode": "library_contract", "counterparty": COUNTERPARTY})

        assert payload["question"] == QUESTION
        assert payload["contract"]["title"].removesuffix(".html") == "服务协议样本"
        excerpts = payload["evidence"]
        assert "900万元" not in json.dumps(excerpts, ensure_ascii=False)
        assert "800万元" not in json.dumps(excerpts, ensure_ascii=False)
        self.answers.append(payload["contract"]["itemId"])
        points = [
            {
                "text": statement,
                "citationIds": [next(item["id"] for item in excerpts if statement in item["text"])],
            }
            for statement in (PRICE, PAYMENTS)
        ]
        amounts = [item for item in excerpts if item["text"] == AMOUNT]
        assert len(amounts) == 3
        points.append({"text": AMOUNT, "citationIds": [amounts[1]["id"]]})
        assert all(set(item) == {"id", "text", "section"} for item in excerpts)
        party = next(
            item["id"]
            for item in excerpts
            if "lunar科技公司" in item["text"] and COUNTERPARTY in item["text"]
        )
        return json.dumps({"partyCitationIds": [party], "points": points}, ensure_ascii=False)


def register(client, username):
    response = client.post(
        "/api/auth/register",
        json={"username": username, "password": "Contract test password 123!"},
        headers={"Origin": ORIGIN},
    )
    assert response.status_code == 201, response.text
    cookie = client.cookies[SESSION_COOKIE]
    client.cookies.clear()
    return {"Origin": ORIGIN, "Cookie": f"{SESSION_COOKIE}={cookie}"}


def upload(client, headers, title, document_type, html):
    response = client.post(
        "/api/library/files",
        files={"files": (title + ".html", html.encode(), "text/html")},
        data={"document_type": document_type},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    (item,) = response.json()["items"]
    return item["id"]


def test_assistant_finds_contract_in_body_and_returns_verified_sources(tmp_path):
    database = database_for(tmp_path / "database")
    settings = Settings(
        data_dir=tmp_path / "documents",
        env_file=None,
        environ={"DATA_BANK_COMPANY_NAME": "lunar科技公司"},
    )
    model = ContractModel()
    app = create_app(
        settings,
        overrides={
            "database": database,
            "search_provider": model,
        },
    )

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        owner = register(client, "owner")
        member = register(client, "member")
        contract = upload(
            client,
            owner,
            "服务协议样本",
            "contract",
            "<h1>技术服务协议</h1><p>草案，编制日期：2026-12-10</p>"
            "<p>合同编号：TRAIN-CONTRACT-26</p><p>甲方为lunar科技公司，乙方为拾光数字工坊。</p>"
            f"<h2>服务价款</h2><p>{PRICE}</p><h2>付款节点</h2><p>{PAYMENTS}</p>"
            f"<table><tr><td>第一期</td><td>{AMOUNT}</td><td>提交项目启动说明</td></tr>"
            f"<tr><td>第二期</td><td>{AMOUNT}</td><td>提交项目交付说明</td></tr>"
            f"<tr><td>第三期</td><td>{AMOUNT}</td><td>提交项目验收说明</td></tr></table>",
        )
        upload(
            client,
            owner,
            "合同报价报告",
            "report",
            "<p>lunar科技公司和拾光数字工坊的服务价款参考值为900万元。</p>",
        )
        upload(
            client,
            owner,
            "其他服务协议",
            "contract",
            "<p>甲方为其他科技公司，乙方为拾光数字工坊，服务价款为800万元。</p>",
        )
        conversation = client.post("/api/legal/conversations", json={}, headers=member)
        assert conversation.status_code == 200, conversation.text
        payload = {
            "conversationId": conversation.json()["id"],
            "requestId": str(uuid4()),
            "message": QUESTION,
        }
        stream = client.post(
            "/api/legal/chat",
            json=payload,
            headers={**member, "Accept": "text/event-stream"},
        )
        assert stream.status_code == 200, stream.text
        assert stream.headers["content-type"].startswith("text/event-stream")
        event, data = stream.text.strip().split("\n\n")[-1].splitlines()
        assert event == "event: done", stream.text
        receipt = json.loads(data.removeprefix("data: "))
        assert {key: receipt[key] for key in ("conversationId", "requestId", "cached")} == {
            "conversationId": payload["conversationId"],
            "requestId": payload["requestId"],
            "cached": False,
        }
        saved = client.get(f"/api/legal/chat/requests/{receipt['requestId']}", headers=member)
        assert saved.status_code == 200, saved.text
        assert saved.json()["id"] == receipt["conversationId"]
        answer = saved.json()["messages"][-1]
        assert receipt["assistantMessage"] == answer
        assert answer["kind"] == "library_contract"
        assert answer["status"] == "complete" and answer["requestId"] == receipt["requestId"]
        with closing(database.existing_connection("search")) as connection:
            connection.execute("SET LOCAL enable_seqscan = off")
            plan = connection.execute(
                "EXPLAIN SELECT local_id FROM data_bank_contracts WHERE body LIKE ?",
                (f"%{_search_key(COUNTERPARTY)}%",),
            )
            assert any("data_bank_contracts_body_trgm" in row[0] for row in plan)
        summary = answer["summary"]
        assert [point["text"] for point in summary["points"]] == [PRICE, PAYMENTS, AMOUNT]
        text = summary["conclusion"] + summary["limitations"]
        assert re.search(r"签署日期.{0,15}(未|无法|缺失)|未.{0,15}签署日期", text), text

        readable = client.get(f"/api/library/items/{contract}", headers=member)
        assert readable.status_code == 200
        html = readable.json()["content"]
        assert model.answers == [contract]
        sources = {source["id"]: source for source in answer["sources"]}
        for point in summary["points"]:
            assert point["citationIds"]
            for identifier in point["citationIds"]:
                source = sources[identifier]
                assert source["itemId"] == contract
                assert point["text"] in source["text"] and source["text"] in html

        (amount_citation,) = summary["points"][2]["citationIds"]
        assert sources[amount_citation]["location"] == {
            "occurrence": 1,
            "matchCount": 3,
            "before": "第二期",
            "after": "提交项目交付说明",
        }

        replay = client.post("/api/legal/chat", json=payload, headers=member)
        assert replay.status_code == 200, replay.text
        assert replay.json()["cached"] is True
        assert replay.json()["result"]["sources"] == answer["sources"]
        assert model.lookups == 1
        assert model.answers == [contract]
