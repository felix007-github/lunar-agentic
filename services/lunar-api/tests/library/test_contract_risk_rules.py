from datetime import date

import pytest

from lunar_api.services.risks.rules import RiskMatch, detect_contract_risks


@pytest.mark.parametrize(
    ("clause", "section"),
    [
        ("本合同有效期自2026年1月1日起至2027年2月1日止。", ""),
        ("合同到期日：２０２７年２月１日。", ""),
        ("This Agreement expires on 2027-02-01.", ""),
        ("自2026-01-02起至2027-02-01止。", "第六条 合同期限"),
        ("本合同自2026年2月1日起满一年当日到期。", ""),
        ("本合同有效期自2027年1月3日起第30日到期。", ""),
        ("本合同自2026年12月1日起满两个月之日届满。", ""),
        ("本合同于2027年2月1日到期，乙方须提前30日通知甲方。", ""),
    ],
)
def test_finds_an_explicit_contract_expiry_and_keeps_its_original_quote(clause, section):
    blocks = [{"text": "协议基本信息。"}, {"text": clause, "section": section}]

    assert detect_contract_risks(blocks) == [
        RiskMatch("contract_expiry", clause, 1, date(2027, 2, 1)),
    ]


@pytest.mark.parametrize(
    "clause",
    [
        "合同有效期至2027年2月30日。",
        "若甲方违约，本合同于2027年2月1日到期。",
        "如未收到付款，本协议有效期至2027年2月1日。",
        "若买方违约，则本协议到期日为2027年2月1日。",
        "如遇违约，本协议于2027年2月1日届满。",
        "If Buyer defaults, this Agreement shall expire on 2027-02-01.",
        "This Agreement expires on 2027-02-01 if payment fails.",
        "若甲方违约，本合同于2027年2月1日终止。",
        "如未收到付款，本协议于2027年2月1日终止。",
        "If Buyer defaults, this Agreement shall terminate on 2027-02-01.",
        "本合同可于2027年2月1日提前终止。",
        "本合同自签署之日起30日内完成首次培训。",
        "发票有效期为三个月。",
    ],
)
def test_ignores_invalid_or_conditional_end_dates(clause):
    assert detect_contract_risks([{"text": clause}]) == []


@pytest.mark.parametrize(
    "clause",
    [
        "合同有效期自签署之日起一年。",
        "本合同于2026年12月1日生效，有效期为一年。",
        "本合同自2024年2月29日起满一年当日到期。",
        "This agreement remains valid for twelve months.",
    ],
)
def test_relative_term_with_uncertain_boundary_requires_review(clause):
    assert detect_contract_risks([{"text": clause}]) == [
        RiskMatch("contract_expiry_review", clause, 0)
    ]


def test_conflicting_unconditional_dates_retain_both_source_links_for_review():
    terms = ["合同到期日为2027年2月1日。", "合同到期日为2027年2月8日。"]
    assert detect_contract_risks([{"text": term} for term in terms]) == [
        RiskMatch("contract_expiry_review", term, i) for i, term in enumerate(terms)
    ]


@pytest.mark.parametrize("separator", ["。", "，"])
def test_conditional_end_does_not_suppress_a_fixed_deadline(separator):
    term = "本协议有效期至2028年3月1日"
    text = term + separator + "若甲方未完成交付，本协议于2027年2月1日到期。"
    assert detect_contract_risks([{"text": text}]) == [
        RiskMatch(
            "contract_expiry", term + "。" if separator == "。" else text, 0, date(2028, 3, 1)
        )
    ]


def test_supplemental_and_draft_expiries_do_not_create_a_task():
    clause = "交付验收合格后，甲方应支付尾款。"
    blocks = [
        {"text": "合同到期日为2027年2月8日。付款须提供发票。", "supplemental": True},
        {"text": "软件开发协议（草案）。"},
        {"text": "本协议有效期至2027年2月1日。"},
        {"text": clause},
    ]

    assert detect_contract_risks(blocks) == [RiskMatch("acceptance_payment_review", clause, 3)]


@pytest.mark.parametrize(
    "clause",
    [
        "付款无需验收确认单。",
        "付款不需要提交验收确认单。",
        "验收确认单无需提交即可付款。",
        "付款不以验收确认单为前提。",
        "验收报告并非付款条件。",
        "Payment does not require an acceptance certificate.",
        "Payment may proceed because no acceptance certificate is required.",
        "An acceptance certificate is not required for payment.",
        "Payment is not conditional upon acceptance.",
    ],
)
def test_waived_material_is_not_a_prerequisite_to_review(clause):
    assert detect_contract_risks([{"text": clause}]) == []


def test_prefers_direct_acceptance_link_and_keeps_the_surrounding_condition():
    clause = "首付款无需验收确认单，尾款须待验收合格后支付。"
    blocks = [
        {"text": "提交证明材料及结算文件后，甲方在十个工作日内核对并支付。"},
        {"text": f"分两次付款。{clause}付款节点另有约定。"},
    ]

    assert detect_contract_risks(blocks) == [RiskMatch("acceptance_payment_review", clause, 1)]
