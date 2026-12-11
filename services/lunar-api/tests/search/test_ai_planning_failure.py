"""A failed AI planning RPC must terminate its turn and release the conversation."""

import asyncio
import json
from contextlib import closing
from uuid import uuid4

import httpx
import pytest
from lunar_ai.services.search.planning import plan_messages

from lunar_api.common.errors import ServiceError
from tests.applications.search import create_app
from tests.database import Repository


class Model:
    endpoint = "http://isolated-test-model"

    def __init__(self):
        self.offline = True
        self.calls = 0

    def public(self):
        return {"configured": True, "model": "test-model", "provider": "test", "host": "test"}

    async def capability(self, operation, payload):
        if self.offline:
            raise ServiceError(503, "AI service is unavailable.")
        if operation == "search.plan_messages":
            return plan_messages(payload["message"], payload["history"], payload["context"])
        assert operation == "search.validate_plan"
        return payload["value"]

    async def complete(self, _messages):
        self.calls += 1
        return json.dumps({"mode": "reply", "content": "你好，可以继续提问。"}, ensure_ascii=False)


@pytest.mark.parametrize("stream", [False, True])
def test_ai_offline_before_prompt_build_is_persisted_and_next_turn_can_complete(tmp_path, stream):
    async def scenario():
        repository = Repository(tmp_path / "search-store")
        model = Model()
        app = create_app(repository, provider=model)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:4321", headers={"Origin": "http://127.0.0.1:5100"}) as client:
            chat_id = (await client.post("/api/legal/conversations", json={})).json()["id"]
            request_id = str(uuid4())
            response = await client.post("/api/legal/chat", json={"conversationId": chat_id,
                "requestId": request_id, "message": "你好"},
                headers={"Accept": "text/event-stream"} if stream else {})
            assert response.status_code == (200 if stream else 503), response.text
            assert "AI service is unavailable." in response.text
            chat = repository.conversation(chat_id)
            assert chat["messages"][-1]["status"] == "failed"
            failure = repository.execution(request_id)
            assert failure["kind"] == "error"
            assert failure["calls"] == 0
            assert failure["messages"] == []
            with closing(repository.connect()) as db:
                assert db.execute("SELECT status FROM chat_turns WHERE id=?", (request_id,)).fetchone() == ("failed",)
            assert model.calls == 0
            assert not app.state.search.locks.locked(chat_id)
            model.offline = False
            response = await client.post("/api/legal/chat", json={"conversationId": chat_id,
                "requestId": str(uuid4()), "message": "你好"})
            assert response.status_code == 200, response.text
            assert response.json()["conversation"]["messages"][-1]["status"] == "complete"
            assert model.calls == 1
    asyncio.run(scenario())
