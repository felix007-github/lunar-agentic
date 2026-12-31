"""Authenticated contract RAG over isolated PostgreSQL, with local model/tool doubles."""

import json
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from lunar_api.app import create_app
from lunar_api.common.company_aliases import normalize_company
from lunar_api.config import Settings
from tests.database import TestClient, database_for
from tests.library.test_data_bank_contract_chat import register, upload

OUR_COMPANY = "月航智能科技有限公司"
OUR_ALIAS = "月航智能"
COUNTERPARTY = "北辰信息技术有限公司"
COUNTERPARTY_ALIAS = "北辰科技"
PARTIES = f"甲方：{OUR_COMPANY}；乙方：{COUNTERPARTY}。"
ALIASES = {
    OUR_COMPANY: [OUR_ALIAS],
    COUNTERPARTY: [COUNTERPARTY_ALIAS, "原北辰软件有限公司"],
}


class EvidenceModel:
    endpoint = "https://model.example.test"

    def __init__(self):
        self.plans = {}
        self.expected = {}
        self.lookups = []
        self.answers = []

    def public(self):
        return {"configured": True}

    def expect(
        self, question, counterparty, *, item_id=None, statement=None, parties=(), aliases=False
    ):
        self.plans[question] = counterparty
        if item_id is not None:
            self.expected[question] = {
                "itemId": item_id,
                "statement": statement,
                "parties": parties,
                "aliases": aliases,
            }

    async def complete(self, messages):
        payload = json.loads(messages[-1]["content"])
        if "message" in payload:
            question = payload["message"]
            self.lookups.append(question)
            assert question in self.plans, "Unexpected external/model request."
            return json.dumps(
                {"mode": "library_contract", "counterparty": self.plans[question]},
                ensure_ascii=False,
            )
        question = payload["question"]
        assert question in self.expected, (
            "Ambiguous/missing contracts must not call the answer model."
        )
        expected = self.expected[question]
        assert payload["contract"]["itemId"] == expected["itemId"]
        excerpts = payload["evidence"]
        assert sum(len(item["text"]) for item in excerpts) <= 28_000
        assert all(len(item["text"]) <= 2_000 for item in excerpts)
        assert all(set(item) == {"id", "text", "section"} for item in excerpts)
        statement = expected["statement"]
        excerpt = next(item for item in excerpts if statement in item["text"])
        if expected["aliases"]:
            assert normalize_company(OUR_COMPANY) in payload["companyAliases"]
            assert normalize_company(COUNTERPARTY) in payload["counterpartyAliases"]
        parties = expected["parties"]
        party_ids = (
            [next(item["id"] for item in excerpts if all(name in item["text"] for name in parties))]
            if parties
            else []
        )
        self.answers.append(payload["contract"]["itemId"])
        return json.dumps(
            {
                "partyCitationIds": party_ids,
                "points": [{"text": statement, "citationIds": [excerpt["id"]]}],
            },
            ensure_ascii=False,
        )


@contextmanager
def environment(tmp_path):
    database = database_for(tmp_path / "database")
    model = EvidenceModel()
    app = create_app(
        Settings(
            data_dir=tmp_path / "materials",
            env_file=None,
            environ={
                "DATA_BANK_COMPANY_NAME": OUR_ALIAS,
                "DATA_BANK_COMPANY_ALIASES": json.dumps(ALIASES, ensure_ascii=False),
            },
        ),
        overrides={
            "database": database,
            "search_provider": model,
        },
    )
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        yield SimpleNamespace(
            client=client,
            owner=register(client, "owner"),
            reader=register(client, "reader"),
            catalog=app.state.shared_library,
            model=model,
        )


def ask(env, question):
    conversation = env.client.post("/api/legal/conversations", json={}, headers=env.reader)
    assert conversation.status_code == 200, conversation.text
    payload = {
        "conversationId": conversation.json()["id"],
        "requestId": str(uuid4()),
        "message": question,
    }
    response = env.client.post("/api/legal/chat", json=payload, headers=env.reader)
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result["kind"] == "library_contract"
    return result


def assert_grounded(env, result, item_id, statement):
    assert [point["text"] for point in result["summary"]["points"]] == [statement]
    raw = env.client.get(f"/api/library/items/{item_id}", headers=env.reader)
    assert raw.status_code == 200, raw.text
    html = raw.json()["content"]
    sources = {source["id"]: source for source in result["sources"]}
    for point in result["summary"]["points"]:
        assert point["citationIds"]
        for identifier in point["citationIds"]:
            source = sources[identifier]
            assert source["itemId"] == item_id
            assert statement in source["text"] and source["text"] in html
            assert source["location"]["occurrence"] == 0
            assert source["location"]["matchCount"] == 1


def test_selected_contract_beyond_eight_uses_both_aliases_and_late_question_evidence(tmp_path):
    with environment(tmp_path) as env:
        materials = {}
        filler = "按月支付服务价款，付款后根据验收记录开具发票，结算结果在双方核对后归档。" * 1_200
        assert len(filler) > 28_000
        for number in range(12):
            title = f"北辰综合合作合同第{number:02}号"
            clause = (
                f"乙方应对第{number:02}项目源代码保密五年，违反保密义务应支付违约金人民币五万元。"
            )
            identifier = upload(
                env.client,
                env.owner,
                title,
                "contract",
                f"<h1>{title}</h1><p>{PARTIES}</p><h2>服务内容与付款</h2><p>{filler}{clause}</p>",
            )
            materials[identifier] = (title, clause)
        initial = env.catalog.search_contracts(COUNTERPARTY_ALIAS, OUR_ALIAS)
        assert len(initial) == len(materials)
        first_eight = {item["itemId"] for item in initial[:8]}
        target = next(identifier for identifier in materials if identifier not in first_eight)
        title, clause = materials[target]
        for selector in (f"资料 ID {target}", f"《{title}》"):
            question = (
                f"我方{OUR_ALIAS}与{COUNTERPARTY_ALIAS}的合同，{selector}，"
                "保密期限和违反保密的违约责任是什么？"
            )
            env.model.expect(
                question,
                COUNTERPARTY_ALIAS,
                item_id=target,
                statement=clause,
                parties=(OUR_COMPANY, COUNTERPARTY),
                aliases=True,
            )
            result = ask(env, question)
            assert_grounded(env, result, target, clause)
        assert env.model.answers == [target, target]


@pytest.mark.parametrize("selector_kind", ["id", "title"])
def test_explicit_external_contract_answers_without_inventing_configured_parties(
    tmp_path, selector_kind
):
    with environment(tmp_path) as env:
        title = "外部双方技术合作合同"
        clause = "保密义务自交付之日起持续三年。"
        identifier = upload(
            env.client,
            env.owner,
            title,
            "contract",
            "<p>甲方：云岚制造有限公司；乙方：海潮咨询有限公司。</p>"
            f"<h2>保密义务</h2><p>{clause}</p>",
        )
        selector = f"资料 ID {identifier}" if selector_kind == "id" else f"《{title}》"
        question = f"请查看{selector}，保密期限是多久？"
        env.model.expect(question, "", item_id=identifier, statement=clause)
        result = ask(env, question)
        assert_grounded(env, result, identifier, clause)
        assert OUR_COMPANY not in json.dumps(result["sources"], ensure_ascii=False)


def test_unknown_explicit_id_never_falls_back_to_other_matching_contracts(tmp_path):
    with environment(tmp_path) as env:
        for number in range(2):
            upload(
                env.client,
                env.owner,
                f"合法候选合同{number}",
                "contract",
                f"<p>{PARTIES}</p><p>保密期限为三年，编号{number}。</p>",
            )
        missing = "ffffffffffff"
        assert env.catalog.ids.resolve(missing) is None
        question = f"我方与{COUNTERPARTY_ALIAS}的资料 ID {missing}，保密期限是什么？"
        env.model.expect(question, COUNTERPARTY_ALIAS)
        result = ask(env, question)
        assert "没有找到" in result["summary"]["conclusion"]
        assert not result["summary"]["points"] and not result["sources"]
        assert env.model.answers == []


def test_duplicate_exact_titles_clarify_all_candidates_without_answering(tmp_path):
    with environment(tmp_path) as env:
        title = "同名委托服务协议"
        identifiers = {
            upload(
                env.client,
                env.owner,
                title,
                "contract",
                f"<p>{PARTIES}</p><p>合同批次为{number}，保密期限两年。</p>",
            )
            for number in range(10)
        }
        question = f"请看《{title}》，我方与{COUNTERPARTY_ALIAS}的保密期限是多少？"
        env.model.expect(question, COUNTERPARTY_ALIAS)
        result = ask(env, question)
        assert "多份" in result["summary"]["conclusion"]
        assert all(identifier in result["summary"]["conclusion"] for identifier in identifiers)
        assert not result["sources"] and not result["summary"]["points"]
        assert env.model.answers == []


def test_explicit_id_with_wrong_counterparty_cannot_bypass_source_party_validation(tmp_path):
    with environment(tmp_path) as env:
        clause = "保密义务持续五年。"
        identifier = upload(
            env.client,
            env.owner,
            "真实主体合作协议",
            "contract",
            f"<p>{PARTIES}</p><h2>保密义务</h2><p>{clause}</p>",
        )
        wrong = "西岳数据"
        question = f"我方与{wrong}的资料 ID {identifier}，保密期限是什么？"
        # Deliberately return a valid quotation with the WRONG stated party.
        # The server must reject the model's unsupported subject association.
        env.model.expect(
            question,
            wrong,
            item_id=identifier,
            statement=clause,
            parties=(OUR_COMPANY, COUNTERPARTY),
        )
        result = ask(env, question)
        assert "不足以确认" in result["summary"]["conclusion"]
        assert not result["sources"] and not result["summary"]["points"]
        assert env.model.answers == [identifier]
