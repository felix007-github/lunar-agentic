"""Contract and material routing preserve the user's search scope."""

import json

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.common.company_aliases import CompanyAliases
from lunar_api.services.search.chat import plan_messages, validate_plan


def test_configured_canonical_counterparty_is_grounded_by_an_alias_in_the_question():
    aliases = CompanyAliases({"北京北辰信息技术有限公司": ["北辰科技", "北辰旧名称"]})
    plan = {"mode": "library_contract", "counterparty": "北京北辰信息技术有限公司"}
    assert validate_plan(
        plan, contract_question="和北辰科技的保密期多久？", company_aliases=aliases
    ) == plan
    with pytest.raises(ServiceError):
        validate_plan(plan, contract_question="和另一家公司的合同？", company_aliases=aliases)


def test_empty_party_can_reach_the_explicit_selector_without_fabricating_a_name():
    plan = {"mode": "library_contract", "counterparty": ""}
    assert validate_plan(plan, contract_question="资料 ID abcdef123456 的终止条件？") == plan
    # Outside a configured Data Bank route this mode remains unavailable.
    with pytest.raises(ServiceError):
        validate_plan(plan)


def test_unknown_company_still_has_to_appear_in_the_user_question():
    plan = {"mode": "library_contract", "counterparty": "不存在的主体公司"}
    with pytest.raises(ServiceError):
        validate_plan(plan, contract_question="资料 ID abcdef123456 的付款条款？")
    assert validate_plan(plan, contract_question="和不存在的主体公司的合同？") == plan


def test_planner_has_our_aliases_and_explicit_document_routing_instructions():
    context = {"dataBankCompany": "lunar科技公司", "dataBankCompanyAliases": ["月环科技"]}
    messages = plan_messages("资料 ID abcdef123456 的保密期？", [], context)
    assert "counterparty 返回空字符串" in messages[0]["content"]
    assert json.loads(messages[-1]["content"])["dataBankCompanyAliases"] == ["月环科技"]


def test_material_listing_can_run_independently_of_company_configuration():
    plan = {"mode": "library_lookup", "term": "栖原软件工作室"}
    question = "栖原软件工作室 有和他相关的都列出来"
    assert validate_plan(plan, material_question=question) == plan
    with pytest.raises(ServiceError):
        validate_plan(plan, material_question="查找另一家工作室的相关资料")
    with pytest.raises(ServiceError):
        validate_plan(plan, contract_question=question)
    messages = plan_messages(question, [], {"dataBankMaterials": True})
    assert '"mode":"library_lookup"' in messages[0]["content"]
    assert '"mode":"library_contract"' not in messages[0]["content"]


def test_stale_contract_planner_cannot_add_an_unrequested_bilateral_filter():
    stale_plan = {"mode": "library_contract", "counterparty": "栖原软件工作室"}
    general_question = "栖原软件工作室 有和他相关的都列出来"
    assert validate_plan(
        stale_plan, contract_question=general_question, material_question=general_question
    ) == {"mode": "library_lookup", "term": "栖原软件工作室"}
    assert validate_plan(
        stale_plan, contract_question="栖原软件工作室", material_question="栖原软件工作室"
    ) == {"mode": "library_lookup", "term": "栖原软件工作室"}
    explicit_question = "把我方和栖原软件工作室签的合同都列出"
    assert validate_plan(
        stale_plan, contract_question=explicit_question, material_question=explicit_question
    ) == stale_plan
    clause_question = "和栖原软件工作室的保密期多久？"
    assert validate_plan(
        stale_plan, contract_question=clause_question, material_question=clause_question
    ) == stale_plan
    both_names = "列出 lunar科技公司 和栖原软件工作室共同涉及的资料"
    assert validate_plan(
        stale_plan,
        contract_question=both_names,
        material_question=both_names,
        contract_company="lunar科技公司",
    ) == stale_plan


def test_contract_word_inside_organization_name_does_not_set_contract_scope():
    plan = {"mode": "library_contract", "counterparty": "合同管理软件公司"}
    question = "请查找所有和合同管理软件公司相关的资料"
    assert validate_plan(plan, contract_question=question, material_question=question) == {
        "mode": "library_lookup",
        "term": "合同管理软件公司",
    }
