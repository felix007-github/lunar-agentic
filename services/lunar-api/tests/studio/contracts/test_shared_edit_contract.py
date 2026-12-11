"""Exercise the same public wire fixtures as the application editor tests."""

import json
import shutil
from importlib.resources import files
from pathlib import Path
from runpy import run_path

import pytest
from jsonschema import Draft202012Validator

from lunar_api.schemas.studio.contracts import schema, transport_response, validate
from tests.contract_resources import contract_directory

SYNC_SCRIPT = next(
    directory / "scripts" / "sync_public_contracts.py"
    for directory in Path(__file__).resolve().parents
    if (directory / "scripts" / "sync_public_contracts.py").is_file()
)
SYNC = run_path(str(SYNC_SCRIPT))
CONTRACT_ROOT = contract_directory("lunar-ai-edit-v1")
FIXTURES = CONTRACT_ROOT / "fixtures"


def test_bundled_public_schemas_match_canonical_source():
    bundled = files("lunar_ai.schemas.studio").joinpath("contracts")
    for name in SYNC["PUBLIC_SCHEMAS"]:
        filename = f"{name}.json"
        assert (
            bundled.joinpath(filename).read_bytes()
            == (CONTRACT_ROOT / "schemas" / filename).read_bytes()
        )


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
    bundled = standalone / "src/lunar_ai/schemas/studio/contracts/proposal.json"
    bundled.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="Stale bundled contracts: proposal.json"):
        SYNC["sync_contracts"](standalone, check=True)
    SYNC["sync_contracts"](standalone)
    SYNC["sync_contracts"](standalone, check=True)
