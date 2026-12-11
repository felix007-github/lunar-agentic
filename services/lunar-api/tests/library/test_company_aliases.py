"""Explicit company equivalences remain deterministic and configuration-scoped."""

import json
from pathlib import Path

import pytest

from lunar_api import config
from lunar_api.common.company_aliases import CompanyAliases, normalize_company


def test_alias_lookup_is_bidirectional_and_keeps_canonical_first():
    aliases = CompanyAliases(
        {"北辰信息技术有限公司": ["北辰科技", "原北辰软件有限公司", "北辰科技"]}
    )
    expected = ("北辰信息技术有限公司", "北辰科技", "原北辰软件有限公司")
    for name in expected:
        assert aliases.variants(name) == expected
        assert aliases.canonical(name) == expected[0]
    assert aliases.contains("甲方：北辰信息技术有限公司。", "北辰科技")
    assert aliases.contains("乙方：原北辰软件有限公司。", "北辰信息技术有限公司")


def test_only_explicit_equivalences_are_used_for_similar_company_names():
    aliases = CompanyAliases({"北辰信息技术有限公司": ["北辰科技"]})
    assert aliases.variants("北辰数据科技有限公司") == ("北辰数据科技有限公司",)
    assert not aliases.contains("甲方：北辰数据科技有限公司。", "北辰科技")
    assert not aliases.contains("甲方：北辰信息技术有限公司。", "北辰数据科技有限公司")
    assert CompanyAliases().variants("Alpha Ltd") == ("alphaltd",)
    assert not CompanyAliases().contains("Alpha Limited", "Alpha Ltd")


def test_typography_and_whitespace_normalize_without_changing_literal_punctuation():
    aliases = CompanyAliases({"ＡＢＣ　咨询有限公司": ["ABC咨询", "ａｂｃ 咨询"]})
    assert normalize_company(" ＡＢＣ\n咨询\t有限公司 ") == "abc咨询有限公司"
    assert aliases.variants("ABC 咨询") == ("abc咨询有限公司", "abc咨询")
    assert aliases.contains("签约方：ABC\n咨询有限公司", "ａｂｃ 咨询")
    literal = CompanyAliases({"Alpha%_Company": ["A%_C"]})
    assert literal.contains("乙方为 A%_C。", "Alpha%_Company")
    assert not literal.contains("乙方为 AanythingC。", "Alpha%_Company")
    assert not literal.contains("AlphaAnythingCompany", "Alpha%_Company")


def test_empty_names_never_match_every_document_and_input_mutation_has_no_effect():
    groups = {"Alpha Ltd": ["Alpha"]}
    aliases = CompanyAliases(groups)
    groups["Alpha Ltd"].append("Unrelated")
    assert aliases.variants("Unrelated") == ("unrelated",)
    assert aliases.variants(" \n\t") == ()
    assert not aliases.contains("Any company document", "")
    assert aliases.canonical("  Unknown Company  ") == "Unknown Company"


@pytest.mark.parametrize(
    "groups",
    [
        {"Alpha Ltd": ["Common"], "Beta Ltd": ["Common"]},
        {"Alpha Ltd": ["Common"], "ＣＯＭＭＯＮ": []},
        {"Alpha Ltd": ["B E T A"], "Beta": []},
        {"ＡＢＣ Ltd": [], "abc　ltd": []},
    ],
)
def test_ambiguous_aliases_are_rejected_instead_of_merging_companies(groups):
    with pytest.raises(ValueError, match="DATA_BANK_COMPANY_ALIASES"):
        CompanyAliases(groups)


@pytest.mark.parametrize(
    "groups",
    [
        [],
        {123: []},
        {" ": []},
        {"Company": "Alias"},
        {"Company": {"Alias": True}},
        {"Company": [None]},
        {"Company": [True]},
        {"Company": [123]},
        {"Company": [""]},
        {"Company": ["\n"]},
        {"Company": ["Alias\tLtd"]},
        {"Company": ["Alias\u200bLtd"]},
        {"Company": ["\ud800"]},
    ],
)
def test_malformed_company_groups_are_rejected(groups):
    with pytest.raises(ValueError, match="DATA_BANK_COMPANY_ALIASES"):
        CompanyAliases(groups)


@pytest.mark.parametrize("raw", [None, "", "  ", "{}"])
def test_missing_alias_configuration_preserves_literal_lookup(raw):
    aliases = CompanyAliases.from_json(raw)
    assert aliases.variants("lunar科技公司") == ("lunar科技公司",)
    assert aliases.contains("甲方：lunar科技公司", "lunar科技公司")


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "null",
        "[]",
        "false",
        '{"Company": "Alias"}',
        '{"Company": ["Alias"], "Company": ["Other"]}',
        '{"One": ["Same"], "Two": ["Same"]}',
        123,
    ],
)
def test_invalid_json_or_ambiguous_configuration_fails_at_the_boundary(raw):
    with pytest.raises(ValueError, match="DATA_BANK_COMPANY_ALIASES"):
        CompanyAliases.from_json(raw)


def test_settings_load_explicit_company_aliases_without_changing_the_company_name():
    settings = config.Settings(
        env_file=None,
        environ={
            "DATA_BANK_COMPANY_NAME": "北辰信息技术有限公司",
            "DATA_BANK_COMPANY_ALIASES": json.dumps(
                {"北辰信息技术有限公司": ["北辰科技"]}, ensure_ascii=False
            ),
        },
    )
    assert settings.data_bank_company_name == "北辰信息技术有限公司"
    assert settings.data_bank_company_aliases.variants("北辰科技") == (
        "北辰信息技术有限公司",
        "北辰科技",
    )
    default = config.Settings(env_file=None, environ={})
    assert default.data_bank_company_aliases.variants("北辰科技") == ("北辰科技",)


def test_settings_environment_aliases_override_the_local_file(monkeypatch):
    monkeypatch.setattr(
        config,
        "load_config",
        lambda *args, **kwargs: {"DATA_BANK_COMPANY_ALIASES": '{"Old Co":["Old"]}'},
    )
    settings = config.Settings(
        env_file=Path("unused.env"),
        environ={"DATA_BANK_COMPANY_ALIASES": '{"New Co":["New"]}'},
    )
    assert settings.data_bank_company_aliases.canonical("New") == "New Co"
    assert settings.data_bank_company_aliases.canonical("Old") == "Old"


def test_settings_reject_ambiguous_alias_configuration_before_serving_requests():
    with pytest.raises(ValueError, match="DATA_BANK_COMPANY_ALIASES"):
        config.Settings(
            env_file=None,
            environ={"DATA_BANK_COMPANY_ALIASES": '{"One":["Shared"],"Two":["Shared"]}'},
        )
