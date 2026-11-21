import asyncio
import json
from pathlib import Path

import pytest

from lunar_api.studio.schemas.contracts import transport_response, validate
from lunar_api.studio.services.gateway.provider import GatewayProvider

CASES = json.loads((Path(__file__).parents[1] / "fixtures/provider-parity.json").read_text("utf-8"))


class ScriptedClient:
    def __init__(self, values):
        self.values, self.calls = values, []

    async def complete(self, messages, on_delta=None):
        index = len(self.calls)
        self.calls.append(messages)
        result = self.values[min(index, len(self.values) - 1)]
        return result if isinstance(result, str) else json.dumps(result)


def normalize(value):
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, dict):
        return {
            key: normalize(item)
            for key, item in value.items()
            if key not in ("operationId", "proposalId", "summary")
        }
    return value


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["name"])
def test_legacy_provider_behavior(case):
    async def scenario():
        request = validate("edit_request", case["request"])
        client = ScriptedClient(case["outputs"])
        result = transport_response(request, await GatewayProvider(client).respond(request))
        expected = case["expected"]
        assert result["kind"] == expected["kind"]
        if result["kind"] != "message":
            assert normalize(result) == normalize(expected)
        assert len(client.calls) == len(case["messages"])
        for index, messages in enumerate(client.calls):
            original = case["messages"][index]
            assert messages[0] == original[0]
            assert json.loads(messages[1]["content"]) == json.loads(original[1]["content"])

    asyncio.run(scenario())
