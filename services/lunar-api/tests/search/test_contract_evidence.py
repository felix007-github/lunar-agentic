"""Question-focused snippets retain exact citations without exhausting context on boilerplate."""

import json

import pytest

from lunar_ai.services.search.contract_answers import (
    _BLOCK_LIMIT,
    _BODY_LIMIT,
    _evidence,
    _locate_sources,
)
from lunar_api.common.company_aliases import CompanyAliases
from lunar_api.common.errors import ServiceError
from lunar_api.services.search.contract_answers import answer_contract_question

COMPANY = "月光科技有限公司"
COUNTERPARTY = "北辰信息技术有限公司"
PARTY = f"甲方：{COMPANY}；乙方：{COUNTERPARTY}。"


def contract(blocks, **extra):
    return {"itemId": "0123456789ab", "title": "技术服务合同", "blocks": blocks, **extra}


def block(text, section=""):
    return {"text": text, "section": section}


def assert_original_snippets(document, evidence):
    assert sum(len(item["text"]) for item in evidence) <= _BODY_LIMIT
    assert all(len(item["text"]) <= _BLOCK_LIMIT for item in evidence)
    assert len({item["id"] for item in evidence}) == len(evidence)
    for item in evidence:
        original = document["blocks"][item["blockIndex"]]["text"]
        offset = item["blockOffset"]
        assert item["text"] == original[offset : offset + len(item["text"])]


@pytest.mark.parametrize(
    ("question", "section", "clause"),
    [
        ("保密义务是什么", "信息保护", "乙方不得向第三方披露项目中的商业秘密。"),
        ("如何提前解除合同", "终止条件", "一方可提前三十日书面通知另一方终止本协议。"),
        ("违约责任和赔偿上限是什么", "损害赔偿", "累计赔偿总额不得超过已收取的合同总价。"),
        ("交付延期有什么要求", "成果交付", "交付迟延超过十日时，乙方应提交书面整改方案。"),
        ("开发成果的知识产权属于谁", "成果归属", "定制开发成果的著作权归甲方所有。"),
        ("争议由哪里处理", "争议解决", "争议提交上海仲裁委员会仲裁。"),
        ("个人信息保护有什么约定", "数据保护", "乙方须对接触的个人信息采取加密和最小权限措施。"),
    ],
)
def test_question_relevant_late_clause_survives_large_payment_preface(question, section, clause):
    document = contract(
        [
            block(PARTY, "签约主体"),
            *(block("每笔费用按付款申请和发票材料办理结算。" * 80, "付款条件") for _ in range(40)),
            block(clause, section),
        ]
    )
    selected = _evidence(document, COMPANY, COUNTERPARTY, question)
    assert any(clause in item["text"] for item in selected)
    assert any(PARTY == item["text"] for item in selected)
    assert_original_snippets(document, selected)


def test_late_content_inside_one_huge_block_is_ranked_as_its_own_snippet():
    clause = "双方应承担保密义务，保密期限为协议终止后三年。"
    huge = "双方按项目计划办理各项日常手续。" * 3_000 + clause
    document = contract([block(PARTY, "主体"), block(huge)])
    selected = _evidence(document, COMPANY, COUNTERPARTY, "保密期限有多久")
    chosen = next(item for item in selected if clause in item["text"])
    assert chosen["blockOffset"] > _BODY_LIMIT
    assert_original_snippets(document, selected)


def test_overlapping_windows_keep_query_phrase_at_a_chunk_boundary():
    clause = "知识产权和著作权均由甲方持有。"
    document = contract([block(PARTY), block("甲" * 1_998 + clause + "乙" * 2_100)])
    selected = _evidence(document, COMPANY, COUNTERPARTY, "知识产权归属如何约定")
    assert any(clause in item["text"] for item in selected)
    assert_original_snippets(document, selected)


@pytest.mark.parametrize(
    "question",
    [
        "请总结这份合同的主要条款",
        "请给这份合同做个摘要",
        "概述这份合同",
        "概括合同的大意",
        "这份合同讲了什么",
        "请列出合同要点",
        "整体风险分析",
        "有哪些主要风险",
        "Give me an overview of this contract",
    ],
)
def test_generic_request_samples_distinct_sections_before_filling_one_large_section(question):
    clause = "乙方应在本合同终止后持续承担保密责任。"
    document = contract(
        [
            block(PARTY, "主体"),
            *(block("付款办理说明。" * 300, "付款办理") for _ in range(30)),
            block(clause, "保密责任"),
        ]
    )
    first = _evidence(document, COMPANY, COUNTERPARTY, question)
    assert first == _evidence(document, COMPANY, COUNTERPARTY, question)
    assert any(item["section"] == "付款办理" for item in first)
    assert any(item["text"] == clause for item in first)
    assert_original_snippets(document, first)


def test_summary_covers_the_middle_and_end_of_a_headingless_long_document():
    middle = "双方交接项目成果后应核验全部账号权限。"
    ending = "合同终止后的资料返还义务持续有效。"
    document = contract(
        [
            block(PARTY),
            *(block("办理付款时应按内部流程提交有关材料。" * 100) for _ in range(20)),
            block(middle),
            *(block("相关业务说明及资料存档流程另行记录。" * 100) for _ in range(20)),
            block(ending),
        ]
    )
    selected = _evidence(document, COMPANY, COUNTERPARTY, "请给这份合同做个摘要")
    assert any(item["text"] == middle for item in selected)
    assert any(item["text"] == ending for item in selected)
    assert_original_snippets(document, selected)


@pytest.mark.parametrize(
    ("question", "section", "clause"),
    [
        ("总结保密条款", "保密义务", "乙方不得披露任何商业秘密。"),
        ("概述这份合同的解除条件", "终止条件", "任一方可提前三十日通知终止合同。"),
        ("整体风险分析中的违约赔偿责任", "损害赔偿", "赔偿总额不得超过实际损失。"),
    ],
)
def test_concrete_clause_topic_takes_priority_over_summary_wording(question, section, clause):
    document = contract(
        [
            block(PARTY, "主体"),
            *(block("摘要说明：款项按照费用结算流程办理。" * 200, "付款说明") for _ in range(30)),
            block(clause, section),
        ]
    )
    selected = _evidence(document, COMPANY, COUNTERPARTY, question)
    assert any(item["text"] == clause for item in selected)
    assert not any(item["section"] == "付款说明" for item in selected)
    assert_original_snippets(document, selected)


def test_payment_table_duplicates_and_signing_blocks_keep_exact_occurrence_context():
    document = contract(
        [
            block(PARTY, "主体"),
            block("本合同价款为七十二万元。", "价款"),
            block("第一期", "付款节点"),
            block("二十四万元", "付款节点"),
            block("启动时支付", "付款节点"),
            block("第二期", "付款节点"),
            block("二十四万元", "付款节点"),
            block("交付时支付", "付款节点"),
            block("第三期", "付款节点"),
            block("二十四万元", "付款节点"),
            block("验收时支付", "付款节点"),
            block("签署日期", "签字盖章"),
            block("2026年12月11日", "签字盖章"),
        ]
    )
    selected = _evidence(document, COMPANY, COUNTERPARTY, "合同价款和付款节点是什么")
    assert len([item for item in selected if item["text"] == "二十四万元"]) == 3
    assert any(item["text"] == "签署日期" for item in selected)
    assert any(item["text"] == "2026年12月11日" for item in selected)
    middle = next(item for item in selected if item["blockIndex"] == 6)
    (located,) = _locate_sources(document["blocks"], [middle])
    assert located["location"] == {
        "occurrence": 1,
        "matchCount": 3,
        "before": "第二期",
        "after": "交付时支付",
    }
    assert "blockIndex" not in located and "blockOffset" not in located
    assert_original_snippets(document, selected)


@pytest.mark.anyio
async def test_aliases_select_original_party_evidence_and_validate_company_identity():
    aliases = CompanyAliases({COMPANY: ["月光"], COUNTERPARTY: ["北辰"]})
    clause = "乙方须对本项目的商业秘密承担保密义务。"
    document = contract([block(PARTY, "签约主体"), block(clause, "保密")])

    def lookup(counterparty, company, *, question):
        assert (counterparty, company) == ("北辰", "月光")
        assert question == "和北辰的保密义务是什么"
        return [document]

    async def complete(messages):
        payload = json.loads(messages[-1]["content"])
        assert payload["companyAliases"] == [COMPANY, "月光"]
        assert payload["counterpartyAliases"] == [COUNTERPARTY, "北辰"]
        party = next(item for item in payload["evidence"] if item["text"] == PARTY)
        evidence = next(item for item in payload["evidence"] if item["text"] == clause)
        return json.dumps(
            {
                "partyCitationIds": [party["id"]],
                "points": [{"text": clause, "citationIds": [evidence["id"]]}],
            }
        )

    result = await answer_contract_question(
        lookup, "月光", "北辰", "和北辰的保密义务是什么", complete, company_aliases=aliases
    )
    assert result["summary"]["points"][0]["text"] == clause
    assert result["sources"][0]["text"] == clause


@pytest.mark.anyio
async def test_missing_topic_does_not_fill_context_with_payment_boilerplate_or_fabricate_terms():
    document = contract([block(PARTY, "主体"), block("价款为十万元，首款支付百分之三十。", "付款")])

    async def complete(messages):
        payload = json.loads(messages[-1]["content"])
        assert [item["text"] for item in payload["evidence"]] == [PARTY]
        assert "没有所问条款时 points 返回空数组" in messages[0]["content"]
        return json.dumps({"partyCitationIds": [payload["evidence"][0]["id"]], "points": []})

    result = await answer_contract_question(
        lambda *args, **kwargs: [document], COMPANY, COUNTERPARTY, "保密期限是多久", complete
    )
    assert result["summary"]["points"] == []
    assert result["sources"] == []
    assert "未找到足够的原文依据" in result["summary"]["limitations"]


@pytest.mark.anyio
async def test_explicit_id_only_question_answers_selected_contract_without_assuming_configured_parties():
    clause = "甲乙双方提前三十日通知，可以终止合同。"
    document = contract(
        [block("甲方为星海公司，乙方为远帆公司。", "主体"), block(clause, "终止")],
        selectionKind="id",
    )

    async def complete(messages):
        assert "不假定配置的我方公司是合同当事人" in messages[0]["content"]
        payload = json.loads(messages[-1]["content"])
        source = next(item for item in payload["evidence"] if item["text"] == clause)
        return json.dumps(
            {"partyCitationIds": [], "points": [{"text": clause, "citationIds": [source["id"]]}]}
        )

    result = await answer_contract_question(
        lambda *args, **kwargs: [document], COMPANY, "", "查询资料0123456789ab的终止条件", complete
    )
    assert result["summary"]["points"][0]["text"] == clause


@pytest.mark.anyio
async def test_empty_counterparty_without_explicit_selection_requires_clarification():
    async def no_model(_messages):
        pytest.fail("An unspecified contract must not be sent to the model")

    result = await answer_contract_question(
        lambda *args, **kwargs: [contract([block(PARTY)])], COMPANY, "", "合同如何解除", no_model
    )
    assert result["summary"]["points"] == []
    assert "先指定" in result["summary"]["conclusion"]


@pytest.mark.anyio
async def test_explicit_selection_without_relevant_evidence_does_not_call_a_model():
    document = contract([block("双方应办理付款和开票手续。", "付款")], selectionKind="title")

    async def no_model(_messages):
        pytest.fail("No evidence must not trigger an unsupported model answer")

    result = await answer_contract_question(
        lambda *args, **kwargs: [document], COMPANY, "", "技术服务合同的知识产权归属", no_model
    )
    assert result["summary"]["points"] == []
    assert "没有检索到" in result["summary"]["conclusion"]


@pytest.mark.anyio
async def test_company_query_still_rejects_unverified_party_evidence():
    document = contract(
        [block("甲方为其他公司，乙方为另一公司。", "主体"), block("本合同承担保密义务。", "保密")]
    )

    async def complete(messages):
        source = json.loads(messages[-1]["content"])["evidence"][0]
        return json.dumps({"partyCitationIds": [source["id"]], "points": []})

    result = await answer_contract_question(
        lambda *args, **kwargs: [document], COMPANY, COUNTERPARTY, "保密义务是什么", complete
    )
    assert result["summary"]["points"] == []
    assert "不足以确认双方" in result["summary"]["conclusion"]


@pytest.mark.anyio
async def test_citations_still_cannot_reference_unprovided_excerpts():
    document = contract([block(PARTY), block("保密义务持续一年。", "保密")])

    async def complete(messages):
        party = next(
            item
            for item in json.loads(messages[-1]["content"])["evidence"]
            if item["text"] == PARTY
        )
        return json.dumps(
            {
                "partyCitationIds": [party["id"]],
                "points": [{"text": "没有依据", "citationIds": ["C999"]}],
            }
        )

    with pytest.raises(ServiceError, match="本轮没有提供的原文"):
        await answer_contract_question(
            lambda *args, **kwargs: [document], COMPANY, COUNTERPARTY, "保密义务是什么", complete
        )


@pytest.mark.anyio
async def test_remote_contract_value_must_be_in_the_specific_cited_evidence():
    document = contract([block("总价为八十万元。"), block("首付款占30%。")])

    async def remote(operation, payload):
        assert operation == "search.contract_answer"
        return {
            "summary": {
                "conclusion": "合同条款",
                "points": [{"text": "总价为八十万元。", "citationIds": ["C2"]}],
            },
            "sources": [
                {"id": f"C{i}", "itemId": document["itemId"], "text": entry["text"]}
                for i, entry in enumerate(document["blocks"], 1)
            ],
        }

    with pytest.raises(ServiceError) as error:
        await answer_contract_question(
            lambda *args, **kwargs: [document], COMPANY, COUNTERPARTY, "合同总价", None, remote=remote
        )
    assert error.value.status == 502


@pytest.mark.anyio
async def test_ambiguous_lookup_results_are_not_arbitrarily_selected_downstream():
    first = contract([block(PARTY)])
    second = {**first, "itemId": "bbbbbbbbbbbb"}

    async def no_model(_messages):
        pytest.fail("Ambiguous selection must be clarified before model answering")

    result = await answer_contract_question(
        lambda *args, **kwargs: [first, second],
        COMPANY,
        COUNTERPARTY,
        "bbbbbbbbbbbb的付款约定",
        no_model,
    )
    assert "多份" in result["summary"]["conclusion"]
    assert "共匹配到 2 份" in result["summary"]["conclusion"]
    assert first["itemId"] in result["summary"]["conclusion"]
    assert second["itemId"] in result["summary"]["conclusion"]


@pytest.mark.anyio
async def test_duplicate_title_clarification_is_neutral_and_bounds_displayed_choices():
    choices = [
        contract([block("签约双方另见原文。")], itemId=f"{number:012x}", selectionKind="title")
        for number in range(30)
    ]

    async def no_model(_messages):
        pytest.fail("Duplicate titles must be disambiguated with an ID")

    result = await answer_contract_question(
        lambda *args, **kwargs: choices, COMPANY, "", "技术服务合同摘要", no_model
    )
    conclusion = result["summary"]["conclusion"]
    assert "资料 ID 明确指定" in conclusion
    assert "双方名称" not in conclusion and "合同名称" not in conclusion
    assert "共匹配到 30 份，仅展示前 20 份" in conclusion
    assert conclusion.count("（资料 ID ") == 20
    assert choices[19]["itemId"] in conclusion and choices[20]["itemId"] not in conclusion
