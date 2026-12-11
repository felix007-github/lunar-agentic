import asyncio
import json
from copy import deepcopy

import pytest
from lunar_ai.services.studio.gateway.provider import GatewayProvider

from lunar_api.common.studio.errors import ServiceError
from lunar_api.runtime.studio.config import Settings
from tests.database import TestClient
from tests.factories import studio_app as create_app
from tests.studio.fakes import StreamingModel


def validation_request():
    return {
        "protocolVersion": "document-validation/v1",
        "requestId": "validation-1",
        "documentId": "doc",
        "skill": {
            "id": "skill",
            "name": "Review",
            "version": "1",
            "instructions": "Read-only validation",
            "rules": [
                {
                    "id": "rule",
                    "title": "Check evidence",
                    "severity": "warning",
                    "instruction": "Verify the evidence",
                }
            ],
            "references": [],
            "examples": [],
        },
        "items": [
            {
                "amendmentId": "amendment",
                "amendmentType": "replace",
                "instruction": "Replace wording",
                "sourceText": "Original",
                "sourceFound": True,
                "targetMarkers": [
                    {
                        "anchorId": "anchor",
                        "text": "New wording",
                        "action": "replace",
                        "amendmentType": "replace",
                        "sourceProvision": "1",
                        "targetProvision": "1",
                        "effectiveDate": "",
                        "effectiveDateStatus": "",
                    }
                ],
            }
        ],
    }


def provider_result():
    return {
        "results": [
            {
                "amendmentId": "amendment",
                "checks": [
                    {
                        "ruleId": "rule",
                        "status": "verified",
                        "summary": "The evidence matches.",
                        "confidence": 0.9,
                        "targetAnchorIds": ["anchor"],
                    }
                ],
            }
        ]
    }


def test_consolidation_chat_and_validation_http():
    config = Settings(_env_file=None, ai_provider="none", retrieval_provider="none")
    model = StreamingModel("The selected amendment replaces wording.")
    with TestClient(create_app(config, provider=GatewayProvider(model))) as client:
        response = client.post(
            "/api/ai-editor/consolidation/chat",
            json={
                "protocolVersion": "consolidation-chat/v1",
                "requestId": "chat-1",
                "documentId": "doc",
                "message": "Explain this amendment",
                "reviewSummary": {
                    "totalAmendments": 1,
                    "validatedAmendments": 0,
                    "amendmentsNeedingReview": 1,
                },
            },
        )
        assert response.status_code == 200 and response.json()["requestId"] == "chat-1"
        model.output = json.dumps(provider_result())
        response = client.post("/api/ai-editor/validation", json=validation_request())
        assert response.status_code == 200
        assert response.json()["results"] == provider_result()["results"]
        body = validation_request()
        body["skill"]["rules"] *= 2
        assert client.post("/api/ai-editor/validation", json=body).status_code == 400


@pytest.mark.parametrize(
    "mutation",
    ["amendment", "rule", "anchor", "missing-rule", "duplicate-rule", "duplicate-amendment"],
)
def test_validation_rejects_invented_missing_or_duplicate_results(mutation):
    result = deepcopy(provider_result())
    item = result["results"][0]
    if mutation == "amendment":
        item["amendmentId"] = "invented"
    elif mutation == "rule":
        item["checks"][0]["ruleId"] = "invented"
    elif mutation == "anchor":
        item["checks"][0]["targetAnchorIds"] = ["invented"]
    elif mutation == "missing-rule":
        item["checks"] = []
    elif mutation == "duplicate-rule":
        item["checks"] *= 2
    else:
        result["results"] *= 2

    async def scenario():
        provider = GatewayProvider(StreamingModel(json.dumps(result)))
        with pytest.raises(ServiceError) as failure:
            await provider.validate_consolidation(validation_request())
        assert failure.value.status == 502

    asyncio.run(scenario())
