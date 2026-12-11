"""Explicit contract selectors are resolved before bounded broad recall."""

from lunar_api.common.company_aliases import CompanyAliases
from tests.library.test_shared_library import environment as environment
from tests.library.test_shared_library import public_id, uploaded

COMPANY = "lunar科技公司"
COUNTERPARTY = "拾光数字工坊"


def contract(env, number, *, title=None, owner=None, library=None, body=None, kind="contract"):
    owner, library = owner or env.owner, library or env.owner_library
    item = uploaded(
        library,
        owner,
        f"服务协议第{number:02d}号.html",
        body=(
            body or f"<h1>服务协议 {number}</h1><p>甲方为{COMPANY}，乙方为{COUNTERPARTY}。</p>"
        ).encode(),
        kind=kind,
    )
    if title:
        library.rename(item["id"], title)
    return item, public_id(env, owner, item["id"])


def test_explicit_public_id_and_name_can_select_a_contract_beyond_eight_candidates(environment):
    env = environment
    entries = [contract(env, number) for number in range(12)]
    broad = env.catalog.search_contracts(COUNTERPARTY, COMPANY)
    assert len(broad) == 8
    identifiers = {item["itemId"] for item in broad}
    item, identifier = next(entry for entry in entries if entry[1] not in identifiers)

    for question in (
        f"请看资料 ID：{identifier}，付款约定是什么？",
        f"请看《{item['title']}》的付款约定。",
        f"请看《{item['title'].removesuffix('.html')}》的付款约定。",
        f"{item['title']}的付款约定是什么？",
    ):
        (found,) = env.catalog.search_contracts(COUNTERPARTY, COMPANY, question=question)
        assert found["itemId"] == identifier


def test_duplicate_exact_titles_are_not_silently_reduced_to_eight_or_one(environment):
    env = environment
    entries = [contract(env, number, title="重复标题服务协议") for number in range(10)]
    found = env.catalog.search_contracts(
        COUNTERPARTY, COMPANY, question="请看《重复标题服务协议》。"
    )
    assert {item["itemId"] for item in found} == {identifier for _, identifier in entries}
    assert len(found) == 10


def test_specific_title_beats_a_known_title_contained_inside_it(environment):
    env = environment
    contract(env, 1, title="项目技术服务合同")
    _, target = contract(env, 2, title="项目技术服务合同补充协议")
    (found,) = env.catalog.search_contracts(
        COUNTERPARTY, COMPANY, question="项目技术服务合同补充协议的付款期限是什么？"
    )
    assert found["itemId"] == target


def test_unknown_explicit_ids_or_titles_never_fall_back_to_some_other_contract(environment):
    env = environment
    contract(env, 1)
    for question in (
        "资料 ID ffffffffffff 的付款约定？",
        "资料 ID 为 111111111111 的付款约定？",
        "请看《不存在的服务协议》。",
        "资料名称：不存在的服务协议，付款怎么约定？",
        "资料ID shared:0123456789abcdef0123456789abcdef:review:anything 的约定？",
        "资料ID 0123456789abcdef0123456789abcdef 的约定？",
    ):
        assert env.catalog.search_contracts(COUNTERPARTY, COMPANY, question=question) == []


def test_unknown_clause_quotes_and_invoice_numbers_do_not_become_resource_selectors(environment):
    env = environment
    _, identifier = contract(env, 1)
    for question in (
        "请问“付款”如何约定？",
        "发票号 123456789012 对应的付款安排？",
        "请问合同名称是什么，付款如何约定？",
        "请解释名为“付款”的条款。",
    ):
        (found,) = env.catalog.search_contracts(COUNTERPARTY, COMPANY, question=question)
        assert found["itemId"] == identifier


def test_explicit_targets_keep_shared_contract_scope_and_current_revision_checks(environment):
    env = environment
    _, unrelated = contract(env, 1, kind="law")
    assert env.catalog.search_contracts(COUNTERPARTY, COMPANY, question=f"资料ID {unrelated}") == []
    item, identifier = contract(
        env, 2, owner=env.member, library=env.member_library, title="成员合同旧名称"
    )
    (found,) = env.catalog.search_contracts(COUNTERPARTY, COMPANY, question=f"资料ID {identifier}")
    assert found["itemId"] == identifier
    env.member_library.rename(item["id"], "成员合同重命名")
    assert (
        env.catalog.search_contracts(COUNTERPARTY, COMPANY, question="请看《成员合同旧名称》。")
        == []
    )
    (renamed,) = env.catalog.search_contracts(
        COUNTERPARTY, COMPANY, question="请看《成员合同重命名》。"
    )
    assert renamed["itemId"] == identifier
    env.member_library.delete(item["id"])
    assert (
        env.catalog.search_contracts(COUNTERPARTY, COMPANY, question=f"资料ID {identifier}") == []
    )


def test_literal_company_alias_groups_are_used_in_both_party_predicates(environment):
    env = environment
    env.settings.data_bank_company_aliases = CompanyAliases(
        {"lunar科技公司": ["月环科技"], "拾光数字工坊": ["拾光工坊"]}
    )
    _, identifier = contract(env, 1, body="<p>甲方为月环科技，乙方为拾光工坊。</p>")
    (found,) = env.catalog.search_contracts(COUNTERPARTY, COMPANY)
    assert found["itemId"] == identifier
    (reversed_alias,) = env.catalog.search_contracts("拾光工坊", "月环科技")
    assert reversed_alias["itemId"] == identifier
    assert env.catalog.search_contracts("拾光%", "月环科技") == []


def test_explicit_selector_does_not_substitute_a_different_document_for_missing_parties(
    environment,
):
    env = environment
    _, specific = contract(env, 1, body="<p>甲方名称待核验，乙方名称待核验。</p>")
    contract(env, 2)
    (found,) = env.catalog.search_contracts(COUNTERPARTY, COMPANY, question=f"资料ID {specific}")
    assert found["itemId"] == specific
    # The caller must still ground party membership before producing an answer.
    assert COUNTERPARTY not in "".join(block["text"] for block in found["blocks"])


def test_id_and_title_only_followups_are_supported_without_unbounded_partyless_lookup(environment):
    env = environment
    item, identifier = contract(env, 1)
    for question, kind in ((f"资料ID {identifier}", "id"), (f"请看《{item['title']}》", "title")):
        (found,) = env.catalog.search_contracts("", COMPANY, question=question)
        assert found["itemId"] == identifier and found["selectionKind"] == kind
    assert env.catalog.search_contracts("", COMPANY, question="付款约定是什么？") == []
    assert env.catalog.search_contracts(COUNTERPARTY, "", question="付款约定是什么？") == []


def test_direct_review_lookup_refreshes_latest_bytes_and_drops_removed_case_ids(environment):
    env = environment
    original, _ = contract(env, 1)
    opened = env.owner_library.open_html_review(original["id"])
    identifier = public_id(env, env.owner, opened["itemId"])
    question = f"资料 ID {identifier} 的约定"
    assert len(env.catalog.search_contracts("", COMPANY, question=question)) == 1
    case_id = opened["reviewCaseId"]
    env.owner_store.update_review_case_html(
        case_id,
        "<p>Only the saved latest text remains.</p>",
        expected_version=env.owner_store.get_review_case(case_id)["html_version"],
    )
    (latest,) = env.catalog.search_contracts("", COMPANY, question=question)
    assert "Only the saved latest text remains." in "".join(
        block["text"] for block in latest["blocks"]
    )
    env.owner_library.delete_review(case_id)
    assert env.catalog.search_contracts("", COMPANY, question=question) == []
