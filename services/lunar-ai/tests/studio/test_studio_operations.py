import asyncio

import httpx
import pytest

from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings
from lunar_ai.errors import AIServiceError

TOKEN = "studio-operations-test-token"
STREAM_REQUEST_ERRORS = [
    pytest.param({}, 422, "invalid-ai-request", id="missing-request"),
    pytest.param({"request": None}, 400, "invalid-request", id="null-request"),
    pytest.param({"request": {}}, 400, "invalid-request", id="invalid-request-object"),
]


@pytest.fixture
def studio_transport(tmp_path):
    settings = Settings(environ={"LUNAR_AI_TOKEN": TOKEN}, env_file=tmp_path / "absent.env")
    return httpx.ASGITransport(app=create_app(settings))


@pytest.mark.parametrize(
    "operation",
    ["studio.respond", "studio.respond_stream", "studio.consolidation", "studio.validation"],
)
def test_studio_operation_requires_request(studio_transport, operation):
    async def scenario():
        async with httpx.AsyncClient(
            transport=studio_transport, base_url="http://ai.test"
        ) as client:
            headers = {"X-Lunar-AI-Token": TOKEN}
            missing = await client.post(
                "/internal/execute", headers=headers, json={"operation": operation, "payload": {}}
            )
            invalid = await client.post(
                "/internal/execute",
                headers=headers,
                json={"operation": operation, "payload": {"request": None}},
            )
        assert missing.status_code == 422
        assert missing.json()["error"]["status"] == 422
        assert missing.json()["error"]["code"] == "invalid-ai-request"
        assert invalid.status_code == 400
        assert invalid.json()["error"]["code"] == "invalid-request"

    asyncio.run(scenario())


@pytest.mark.parametrize(("payload", "status", "code"), STREAM_REQUEST_ERRORS)
def test_studio_stream_rejects_invalid_request_before_opening(
    studio_transport, payload, status, code
):
    async def scenario():
        async with httpx.AsyncClient(
            transport=studio_transport, base_url="http://ai.test"
        ) as client:
            async with client.stream(
                "POST",
                "/internal/execute",
                headers={"X-Lunar-AI-Token": TOKEN},
                json={"operation": "studio.respond_stream", "payload": payload, "stream": True},
            ) as response:
                assert response.status_code == status
                assert response.headers["content-type"] == "application/json"
                await response.aread()
                assert response.json()["error"]["status"] == status
                assert response.json()["error"]["code"] == code

    asyncio.run(scenario())


@pytest.mark.parametrize(("payload", "status", "code"), STREAM_REQUEST_ERRORS)
def test_studio_stream_client_reports_invalid_request(studio_transport, payload, status, code):
    async def scenario():
        async with httpx.AsyncClient(transport=studio_transport) as http:
            client = AIClient("http://ai.test", TOKEN, client=http)
            with pytest.raises(AIServiceError) as caught:
                async for _ in client.stream("studio.respond_stream", payload):
                    pytest.fail("Unexpected Studio stream event")
        assert caught.value.status == status
        assert caught.value.code == code

    asyncio.run(scenario())
