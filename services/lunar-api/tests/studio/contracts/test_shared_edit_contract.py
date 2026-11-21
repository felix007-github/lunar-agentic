"""Exercise the same public wire fixtures as the application editor tests."""

import json
import runpy
import shutil
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from lunar_api.studio.schemas.contracts import schema, transport_response, validate

SERVICE_ROOT = Path(__file__).resolve().parents[3]
SYNC = runpy.run_path(str(SERVICE_ROOT / "scripts/sync_public_contracts.py"))
CONTRACT_ROOT = SYNC["contract_root"](SERVICE_ROOT)
FIXTURES = CONTRACT_ROOT / "fixtures"


def test_bundled_public_schemas_match_canonical_source():
    SYNC["sync_contracts"](SERVICE_ROOT, check=True)


@pytest.mark.parametrize("name", SYNC["PUBLIC_SCHEMAS"])
def test_public_schema_is_valid_and_bundled(name):
    canonical = json.loads((CONTRACT_ROOT / "schemas" / f"{name}.json").read_text("utf-8"))
    Draft202012Validator.check_schema(canonical)
    assert schema(name) == canonical


@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("*-request.json")), ids=lambda p: p.stem)
def test_shared_request_fixture(fixture):
    request = json.loads(fixture.read_text("utf-8"))
    validate("edit_request", request)
    manifest = json.loads((CONTRACT_ROOT / "contract.json").read_text("utf-8"))
    assert request["protocolVersion"] == manifest["protocolVersion"]
    assert request["offsetUnit"] == manifest["offsetUnit"]
    assert set(request["allowedOperations"]) <= set(manifest["allowedOperations"])


@pytest.mark.parametrize("fixture", sorted(FIXTURES.glob("*-proposal.json")), ids=lambda p: p.stem)
def test_shared_proposal_and_transport_fixture(fixture):
    proposal = json.loads(fixture.read_text("utf-8"))
    assert validate("proposal", proposal) == proposal
    request_path = fixture.with_name(fixture.name.replace("-proposal.json", "-request.json"))
    request = validate("edit_request", json.loads(request_path.read_text("utf-8")))
    response = transport_response(request, {"kind": "proposal", "proposal": proposal})
    assert response["proposal"] == proposal
    assert response["requestId"] == request["requestId"]


def test_sync_detects_drift_and_supports_standalone_source_distribution(tmp_path):
    standalone = tmp_path / "service"
    shutil.copytree(CONTRACT_ROOT, standalone / "contracts/lunar-ai-edit-v1")
    SYNC["sync_contracts"](standalone)
    SYNC["sync_contracts"](standalone, check=True)
    bundled = standalone / "src/lunar_api/studio/schemas/contracts/proposal.json"
    bundled.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Stale bundled contracts: proposal.json"):
        SYNC["sync_contracts"](standalone, check=True)
    SYNC["sync_contracts"](standalone)
    SYNC["sync_contracts"](standalone, check=True)
