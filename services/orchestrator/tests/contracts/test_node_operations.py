import asyncio
import json
from copy import deepcopy
from pathlib import Path

import pytest

from orchestrator.core.errors import ServiceError
from orchestrator.schemas.contracts import transport_response, validate
from orchestrator.services.gateway.prompts import model_messages, scope_messages
from orchestrator.services.gateway.provider import GatewayProvider
from tests.fakes import StreamingModel

ROOT = Path(__file__).resolve().parents[4] / "contracts/lunar-ai-edit-v1/fixtures"
# The shared contract is also included under the service root in source distributions.
if not ROOT.is_dir():
    ROOT = Path(__file__).resolve().parents[2] / "contracts/lunar-ai-edit-v1/fixtures"
BODY = json.loads((ROOT / "edit-node-request.json").read_text("utf-8"))


@pytest.mark.parametrize(
    "action,extra",
    [
        ("delete", {}),
        ("insert_before", {"content": [{"tagName": "p", "text": "Introduction"}]}),
        ("insert_after", {"content": [{"tagName": "p", "text": "Notes"}]}),
        ("replace", {"content": [{"tagName": "p", "text": "Revised"}]}),
        ("move_before", {"destinationId": "node-1"}),
        ("move_after", {"destinationId": "node-1"}),
    ],
)
def test_generic_actions_bind_only_request_targets(action, extra):
    result = {
        "kind": "edit_node",
        "action": action,
        "candidateId": "node-2",
        "summary": "Edit",
        **extra,
    }
    model = StreamingModel(json.dumps(result))
    request = validate("edit_request", deepcopy(BODY))
    response = transport_response(request, asyncio.run(GatewayProvider(model).respond(request)))
    assert response["kind"] == "proposal"
    operation = response["proposal"]["operations"][0]
    assert operation["type"] == "edit_node" and operation["action"] == action
    assert operation["target"] == request["context"]["nodeCandidates"][1]["target"]
    if "destinationId" in extra:
        assert operation["destination"] == request["context"]["nodeCandidates"][0]["target"]
    assert response["proposal"]["baseVersion"] == request["baseVersion"]


def test_prompts_expose_semantic_relationships_without_source_coordinates():
    payload = json.loads(model_messages(BODY)[1]["content"])
    assert payload["context"]["nodeCandidates"][0]["selected"] is True
    assert payload["context"]["nodeCandidates"][1]["tagName"] == "table"
    assert '"sourceKey"' not in json.dumps(payload)
    scope = json.loads(scope_messages(BODY)[1]["content"])
    assert scope["nodeReferences"] == payload["context"]["nodeCandidates"]


@pytest.mark.parametrize("candidate", ["invented", "node-1"])
def test_unknown_target_and_self_move_do_not_produce_proposals(candidate):
    result = {
        "kind": "edit_node",
        "action": "move_after",
        "candidateId": candidate,
        "destinationId": candidate,
        "summary": "Move",
    }
    response = asyncio.run(GatewayProvider(StreamingModel(json.dumps(result))).respond(BODY))
    assert response["kind"] == "message"


@pytest.mark.parametrize(
    "content",
    [
        [{"tagName": "script", "text": "bad"}],
        [{"tagName": "p", "text": "safe", "onclick": "bad"}],
        [{"tagName": "table", "children": [{"tagName": "p", "text": "invalid"}]}],
        [{"tagName": "p", "text": "x" * 20001}],
    ],
)
def test_unsafe_or_invalid_content_is_rejected(content):
    result = {
        "kind": "edit_node",
        "action": "replace",
        "candidateId": "node-2",
        "content": content,
        "summary": "Replace",
    }
    with pytest.raises(ServiceError):
        validate("model_output", result)


def test_node_catalog_rejects_duplicates_and_tag_drift():
    for mutation in ("duplicate", "tag"):
        request = deepcopy(BODY)
        nodes = request["context"]["nodeCandidates"]
        if mutation == "duplicate":
            nodes.append(nodes[-1])
        else:
            nodes[-1]["tagName"] = "p"
        with pytest.raises(ServiceError):
            validate("edit_request", request)


def test_old_clients_do_not_receive_new_operations():
    request = deepcopy(BODY)
    request["allowedOperations"] = ["replace_text"]
    model = StreamingModel(
        json.dumps(
            {"kind": "edit_node", "action": "delete", "candidateId": "node-2", "summary": "Delete"}
        )
    )
    assert asyncio.run(GatewayProvider(model).respond(request))["kind"] == "message"


def test_embedded_wire_operations_match_the_canonical_definition():
    from orchestrator.schemas.contracts import schema

    def collect(value):
        if isinstance(value, list):
            return [item for child in value for item in collect(child)]
        if not isinstance(value, dict):
            return []
        if value.get("properties", {}).get("type", {}).get("const") == "edit_node":
            return [value]
        return [item for child in value.values() for item in collect(child)]

    expected = schema("node_operation")["oneOf"]
    for name in ("proposal", "edit_response", "provider_result"):
        assert collect(schema(name)) == expected
