import json
from copy import deepcopy
from pathlib import Path

import pytest
from lunar_ai.services.studio.gateway.output import parse_output, parse_scope

from lunar_api.common.studio.errors import ServiceError
from lunar_api.schemas.studio.contracts import validate

CASES = json.loads((Path(__file__).parents[1] / "fixtures/provider-parity.json").read_text("utf-8"))


@pytest.mark.parametrize(
    "mutation",
    ["length", "reversed", "duplicate-operations", "budget", "conversation", "extra-field"],
)
def test_request_security_boundaries(mutation):
    request = deepcopy(CASES[0]["request"])
    if mutation == "length":
        request["context"]["selection"]["range"]["expectedText"] = "Changed"
    elif mutation == "reversed":
        request["context"]["selection"]["range"]["from"] = 20
    elif mutation == "duplicate-operations":
        request["allowedOperations"] *= 2
    elif mutation == "budget":
        request["context"]["budget"]["usedContentCharacters"] = 99999
    elif mutation == "conversation":
        request["conversation"]["exchanges"][0]["response"] = "x" * 12001
    else:
        request["operations"] = []
    with pytest.raises(ServiceError):
        validate("edit_request", request)


def test_candidates_structure_and_literal_completeness_are_validated():
    for name, mutation in (
        ("candidate", lambda r: r["context"]["editCandidates"][0].update(text="drift")),
        (
            "candidate",
            lambda r: r["context"]["editCandidates"].append(r["context"]["editCandidates"][0]),
        ),
        (
            "summary",
            lambda r: r["context"]["documentStructure"]["blocks"][0].update(parentId="future"),
        ),
        ("summary-reduce", lambda r: r["context"]["documentSummaryParts"].reverse()),
        (
            "literal-all",
            lambda r: r["context"].update(
                editCandidatesTruncated=True,
                editCandidatesCompleteForLiteral={
                    "matchText": "prepared by",
                    "replacementText": "issued by",
                },
            ),
        ),
    ):
        request = deepcopy(next(case["request"] for case in CASES if case["name"] == name))
        mutation(request)
        with pytest.raises(ServiceError):
            validate("edit_request", request)


@pytest.mark.parametrize(
    "payload",
    [
        '{"kind":"replace_selection","replacementText":"x","target":{"from":0}}',
        '{"kind":"replace_selection",broken}',
        '{"scope":"document","summary":"route","kind":"message","message":"mixed"}',
    ],
)
def test_plain_fallback_cannot_promote_malformed_editing_output(payload):
    with pytest.raises(ServiceError):
        parse_output(payload, plain=True) if "scope" not in payload else parse_scope(payload)


def test_model_defaults_trim_and_utf16_survives_normalization():
    result = validate(
        "model_output",
        {
            "kind": "format_all_text",
            "matchText": "Beta",
            "addTags": ["b"],
            "removeTags": [],
            "summary": " Format ",
        },
        status=502,
    )
    assert result["targetScope"] == "matches" and result["summary"] == "Format"
    request = deepcopy(CASES[0]["request"])
    request["context"]["selection"]["range"].update(expectedText="😀", to=2)
    validate("edit_request", request)
    request["context"]["selection"]["range"]["to"] = 1
    with pytest.raises(ServiceError):
        validate("edit_request", request)
