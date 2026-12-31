"""Regression tests for grounded answers across retrieval, contracts and attachments."""

import asyncio
import json

import pytest

from lunar_ai.common.search.evidence_values import has_supported_values
from lunar_ai.errors import AIServiceError
from lunar_ai.services.search.contract_answers import answer_contract_question
from lunar_ai.services.search.documents import answer_document
from lunar_ai.services.search.snapshots import DocumentBlock, DocumentContent


@pytest.mark.parametrize(
    ("conclusion", "quote"),
    [
        ("总价人民币８０万元。", "合同金额为捌拾萬圆整。"),
        ("总价 **CNY 800,000.00**。", "合同总价为人民币八十万元。"),
        ("金额为800,000。", "合同总金额八十万元。"),
        ("预付款占 30%。", "The first payment is thirty percent."),
        ("签署于 2026-11-17。", "签订日期：二〇二六年十一月十七日。"),
        ("合同于2026年11月签署。", "签署日期：2026-11-17。"),
        ("履行期限十四日。", "The period is fourteen days."),
        ("Effective date: Dec. 12, 2026", "2026 年 12 月 12 日生效。"),
        ("RTO 为120分钟，RPO为24小时。", "恢复时间目标两小时；恢复点目标为二十四小时。"),
        ("质保期 12 个月。", "Warranty: one year."),
        ("分三期付款。", "本合同价款分三期支付。"),
        ("款项分 3 次付清。", "The price is due in three installments."),
        ("付款期限 10–15 个工作日。", "Pay in ten to fifteen business days."),
        ("合同第 12 条没有约定付款日期。", "付款另议。"),
        ("第一份材料是一份协议。", "协议正文。"),
        ("《2026年度报告》没有约定付款日期。", "付款另议。"),
        ("共76份会议纪要。", "There were 76 records."),
        ("总额为 80 万。", "价格人民币 0.8 million。"),
    ],
)
def test_equivalent_values_and_non_factual_numbers(conclusion, quote):
    assert has_supported_values(conclusion, [{"text": quote, "title": "2026年度报告"}])


@pytest.mark.parametrize(
    ("conclusion", "quote"),
    [
        ("服务价款人民币八百万元。", "服务价款人民币八十万元。"),
        ("总金额约800万。", "合同总金额八十万元。"),
        ("金额 $800,000。", "金额八十万元。"),
        ("总价 1,200,000。", "总价八十万元。"),
        ("违约金约为总价百分之三点五。", "违约金比例为35%。"),
        ("首付款70%，尾款30%。", "预付款为百分之三十，余款70%。"),
        ("合同签署于2026-02-01。", "签署日期2026-01-01，生效日期2026-02-01。"),
        ("签署日期2026年11月11日。", "签署于2026年11月。"),
        ("期限18天。", "The period is nineteen days."),
        ("有效期至 2026 年 2 月 30 日。", "有效期至 2026 年 2 月 28 日。"),
        ("总价为24万元，预付款为80万元。", "总价为80万元，预付款为24万元。"),
        ("支付期限10天。", "乙方申请后十个工作日。"),
        ("The period is 5 to 10 days.", "期限为七至十日。"),
        ("RTO 24h, RPO 2h", "恢复时间目标两小时，恢复点目标二十四小时。"),
        ("总价为 80 万元。", "总价不是80万元。"),
        ("每月交付3次。", "每月交付两次。"),
        ("分四期支付。", "本合同价款分三期付款。"),
        ("分三次付款。", "每月交付三次。"),
        ("交货期限5天。", "交货日期另议。"),
    ],
)
def test_false_values_missing_support_and_swapped_roles(conclusion, quote):
    assert not has_supported_values(conclusion, [{"text": quote}])


def test_swapped_values_across_sources_with_roles_in_section_titles():
    sources = [{"section": "首付款", "text": "30%"}, {"section": "尾款", "text": "70%"}]
    assert not has_supported_values("首付款为70%，尾款为30%。", sources)
    assert has_supported_values("首付款为30%，尾款为70%。", sources)


def test_contract_point_cannot_borrow_amount_from_another_points_source():
    contract = {
        "itemId": "service",
        "title": "服务协议",
        "selectionKind": "id",
        "blocks": [
            {"section": "服务", "text": "服务价款为八十万元。"},
            {"section": "服务", "text": "追加服务价款为二十万元。"},
        ],
    }

    async def complete(messages):
        first, second = json.loads(messages[-1]["content"])["evidence"]
        return json.dumps(
            {
                "partyCitationIds": [],
                "points": [
                    {"text": "服务价款为20万元。", "citationIds": [first["id"]]},
                    {"text": "追加服务价款为20万元。", "citationIds": [second["id"]]},
                ],
            }
        )

    with pytest.raises(AIServiceError, match="关键数值"):
        asyncio.run(answer_contract_question([contract], "我司", "", "服务价款是什么？", complete))


@pytest.mark.parametrize("kind", ["library", "attachment"])
@pytest.mark.parametrize("ids", [["b1"], []])
def test_follow_up_checks_cited_blocks_even_if_history_or_an_uncited_block_has_the_value(kind, ids):
    document = DocumentContent(
        "doc",
        "test.html",
        1,
        (
            DocumentBlock("b1", "三天内验收。", False),
            DocumentBlock("b2", "十天内付款。", False),
        ),
    )

    async def complete(_messages):
        return json.dumps({"content": "验收需要10天。", "blockIds": ids})

    with pytest.raises(AIServiceError, match="关键数值"):
        asyncio.run(
            answer_document(
                document, {"kind": kind}, "多久验收？", [{"content": "10天"}], {}, complete
            )
        )
