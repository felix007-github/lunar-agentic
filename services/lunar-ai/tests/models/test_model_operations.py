import asyncio
import json

import httpx
import pytest

from lunar_ai.app import create_app
from lunar_ai.config import Settings
from lunar_ai.errors import AIServiceError

TOKEN = "model-operation-test-token"


class FailingModel:
    async def stream(self, messages):
        yield "partial"
        raise AIServiceError(502, "model-upstream-failed", "The model request failed.")


@pytest.fixture
def model_transport(tmp_path):
    settings = Settings(environ={"LUNAR_AI_TOKEN": TOKEN}, env_file=tmp_path / "absent.env")
    app = create_app(settings, overrides={"models": {"search": FailingModel()}})
    return httpx.ASGITransport(app=app)


@pytest.mark.parametrize("operation", ["model.complete", "model.stream"])
def test_model_rejects_invalid_parameters_before_opening_stream(model_transport, operation):
    async def scenario():
        async with httpx.AsyncClient(
            transport=model_transport, base_url="http://ai.test"
        ) as client:
            async with client.stream(
                "POST",
                "/internal/execute",
                headers={"X-Lunar-AI-Token": TOKEN},
                json={"operation": operation, "payload": {"role": "search"}, "stream": True},
            ) as response:
                assert response.status_code == 422
                assert response.headers["content-type"] == "application/json"
                await response.aread()
                assert response.json()["error"]["code"] == "invalid-model-request"

    asyncio.run(scenario())


def test_model_execution_failure_is_an_error_frame_after_opening_stream(model_transport):
    async def scenario():
        async with httpx.AsyncClient(
            transport=model_transport, base_url="http://ai.test"
        ) as client:
            async with client.stream(
                "POST",
                "/internal/execute",
                headers={"X-Lunar-AI-Token": TOKEN},
                json={
                    "operation": "model.stream",
                    "payload": {"role": "search", "messages": []},
                    "stream": True,
                },
            ) as response:
                assert response.status_code == 200
                assert response.headers["content-type"] == "application/x-ndjson"
                delta, failure = [json.loads(line) async for line in response.aiter_lines()]
        assert delta == {"type": "delta", "text": "partial"}
        assert failure["error"]["status"] == 502
        assert failure["error"]["code"] == "model-upstream-failed"

    asyncio.run(scenario())
