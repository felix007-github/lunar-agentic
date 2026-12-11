import asyncio
import json

import httpx
import pytest

from lunar_ai.app import create_app
from lunar_ai.config import Settings
from lunar_ai.schemas.studio.retrieval import PROTOCOL

TOKEN = "retrieval-internal-test-token"
SCOPE = "lunar_orchestrator_chunks"
SEARCH_REQUEST = {
    "protocolVersion": PROTOCOL,
    "conversationId": "conversation",
    "documentId": "document",
    "baseVersion": {"generation": 0, "revision": 0},
    "instruction": "Find the requested paragraph.",
}


def build_app(tmp_path, *, enabled):
    values = {"LUNAR_AI_TOKEN": TOKEN, "STUDIO_QDRANT_COLLECTION": SCOPE}
    if enabled:
        values.update(
            {
                "STUDIO_RETRIEVAL_PROVIDER": "qdrant",
                "STUDIO_AI_EMBEDDING_ENDPOINT": "http://embeddings.test/v1",
                "STUDIO_AI_EMBEDDING_API_KEY": "test-only",
            }
        )
    return create_app(Settings(environ=values, env_file=tmp_path / "absent.env"))


@pytest.mark.parametrize(
    ("operation", "payload", "status", "code"),
    [
        pytest.param(
            "retrieval.describe",
            {"scope": "unauthorized-scope"},
            403,
            "invalid-retrieval-scope",
            id="unauthorized-scope",
        ),
        pytest.param("retrieval.stage", {}, 422, "invalid-ai-request", id="missing-stage-request"),
        pytest.param(
            "retrieval.stage",
            {"request": None},
            400,
            "invalid-retrieval-request",
            id="invalid-stage-request",
        ),
        pytest.param(
            "retrieval.search",
            {"request": {}, "publication": {}},
            400,
            "invalid-retrieval-request",
            id="invalid-search-request",
        ),
        pytest.param(
            "retrieval.search",
            {"request": SEARCH_REQUEST},
            422,
            "invalid-ai-request",
            id="missing-publication",
        ),
        pytest.param(
            "retrieval.search",
            {"request": SEARCH_REQUEST, "publication": None},
            400,
            "invalid-retrieval-request",
            id="invalid-publication",
        ),
        pytest.param(
            "retrieval.search",
            {"request": SEARCH_REQUEST, "publication": {}},
            409,
            "retrieval-index-stale",
            id="stale-publication",
        ),
    ],
)
def test_retrieval_parameter_errors_are_http_responses(tmp_path, operation, payload, status, code):
    async def scenario():
        app = build_app(tmp_path, enabled=True)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://ai.test",
            headers={"X-Lunar-AI-Token": TOKEN},
        ) as client:
            for stream in (False, True):
                response = await client.post(
                    "/internal/execute",
                    json={
                        "operation": operation,
                        "payload": {"scope": SCOPE, **payload},
                        "stream": stream,
                    },
                )
                assert response.status_code == status
                assert response.headers["content-type"] == "application/json"
                assert response.json()["error"]["status"] == status
                assert response.json()["error"]["code"] == code
        assert not hasattr(app.state.context, "studio_retrieval_cache")

    asyncio.run(scenario())


def test_disabled_retrieval_validates_scope_before_reporting_unavailability(tmp_path):
    async def scenario():
        app = build_app(tmp_path, enabled=False)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://ai.test",
            headers={"X-Lunar-AI-Token": TOKEN},
        ) as client:
            invalid = await client.post(
                "/internal/execute",
                json={"operation": "retrieval.describe", "payload": {}, "stream": True},
            )
            assert invalid.status_code == 403
            assert invalid.headers["content-type"] == "application/json"
            assert invalid.json()["error"]["code"] == "invalid-retrieval-scope"
            response = await client.post(
                "/internal/execute",
                json={
                    "operation": "retrieval.describe",
                    "payload": {"scope": SCOPE},
                    "stream": True,
                },
            )
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/x-ndjson"
            error = json.loads(response.text)["error"]
            assert error["status"] == 503
            assert error["code"] == "retrieval-unavailable"

    asyncio.run(scenario())
