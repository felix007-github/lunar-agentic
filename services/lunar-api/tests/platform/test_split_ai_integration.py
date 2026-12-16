"""Public business API backed by a real, separately listening AI service."""

import json
import socket
import threading
import time
from contextlib import contextmanager
from uuid import uuid4

import httpx
import uvicorn
from lunar_ai.app import create_app as create_ai_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings as AISettings

from lunar_api.app import create_app
from lunar_api.config import Settings
from lunar_api.integrations.search.provider import Provider
from tests.database import TestClient, database_for
from tests.library.test_contract_rag_integration import EvidenceModel
from tests.library.test_data_bank_contract_chat import register, upload

TOKEN = "isolated-ai-boundary-test-credential-12345"
COMPANY = "月航智能科技有限公司"
COUNTERPARTY = "星河信息技术有限公司"
STATEMENT = "乙方应在收到验收确认后十个工作日内交付源代码。"


class StreamingEvidenceModel(EvidenceModel):
    async def stream(self, messages):
        yield await self.complete(messages)


@contextmanager
def listening_ai(app):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    worker.start()

    def stop():
        server.should_exit = True
        worker.join(timeout=10)
        listener.close()
        assert not worker.is_alive(), "Test must close its own AI server."

    try:
        deadline = time.monotonic() + 10
        while not server.started:
            if not worker.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("Isolated AI fixture did not start.")
            time.sleep(0.01)
        yield f"http://127.0.0.1:{listener.getsockname()[1]}", stop
    finally:
        stop()


def test_business_permissions_persistence_and_contract_rag_over_tcp(tmp_path):
    empty_env = tmp_path / "ai.env"
    empty_env.write_text("", encoding="utf-8")
    model = StreamingEvidenceModel()
    ai = create_ai_app(
        AISettings(env_file=empty_env, environ={"LUNAR_AI_TOKEN": TOKEN}),
        overrides={"models": {"search": model}},
    )
    database = database_for(tmp_path / "database")
    question = "请说明这份合同的交付条件。"
    with listening_ai(ai) as (ai_url, stop_ai):
        assert (
            httpx.post(
                ai_url + "/internal/execute",
                json={"operation": "system.status", "payload": {}},
            ).status_code
            == 401
        )
        assert (
            httpx.post(
                ai_url + "/internal/execute",
                headers={"X-Lunar-AI-Token": TOKEN, "Origin": "http://127.0.0.1:5100"},
                json={"operation": "system.status", "payload": {}},
            ).status_code
            == 401
        )
        provider = Provider(
            {"AI_GATEWAY_ENDPOINT": "https://metadata.invalid/v1", "AI_MODEL": "fixture"},
            ai_client=AIClient(base_url=ai_url, token=TOKEN, timeout=10),
        )
        app = create_app(
            Settings(
                data_dir=tmp_path / "files",
                env_file=None,
                environ={"DATA_BANK_COMPANY_NAME": COMPANY},
            ),
            overrides={
                "database": database,
                "search_provider": provider,
            },
        )
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            assert client.get("/api/library/items").status_code == 401
            assert client.get("/api/legal/ai-status").status_code == 401
            owner = register(client, "material-owner")
            reader = register(client, "material-reader")
            outsider = register(client, "other-member")
            state = client.get("/api/legal/state", headers=reader)
            assert state.status_code == 200, state.text
            assert state.json()["configured"] is True
            assert client.get("/api/legal/ai-status", headers=reader).json()["status"] == "ready"
            html = (
                f"<h1>服务合同</h1><p>甲方：{COMPANY}；乙方：{COUNTERPARTY}。</p><p>{STATEMENT}</p>"
            )
            item_id = upload(client, owner, "源代码交付服务合同", "contract", html)
            message = question + f"资料 ID：{item_id}"
            model.expect(
                message,
                "",
                item_id=item_id,
                statement=STATEMENT,
            )
            conversation = client.post("/api/legal/conversations", json={}, headers=reader)
            assert conversation.status_code == 200, conversation.text
            chat_id = conversation.json()["id"]
            payload = {"conversationId": chat_id, "requestId": str(uuid4()), "message": message}
            response = client.post(
                "/api/legal/chat",
                json=payload,
                headers={**reader, "Accept": "text/event-stream"},
            )
            assert response.status_code == 200, response.text
            event, data = response.text.strip().split("\n\n")[-1].splitlines()
            assert event == "event: done", response.text
            receipt = json.loads(data.removeprefix("data: "))
            assert {key: receipt[key] for key in ("conversationId", "requestId", "cached")} == {
                "conversationId": chat_id,
                "requestId": payload["requestId"],
                "cached": False,
            }
            request_path = f"/api/legal/chat/requests/{receipt['requestId']}"
            saved = client.get(request_path, headers=reader)
            assert saved.status_code == 200, saved.text
            assert saved.json()["id"] == receipt["conversationId"]
            answer = saved.json()["messages"][-1]
            assert receipt["assistantMessage"] == answer
            assert answer["status"] == "complete" and answer["requestId"] == receipt["requestId"]
            assert answer["kind"] == "library_contract"
            assert answer["summary"]["points"][0]["text"] == STATEMENT
            assert {source["itemId"] for source in answer["sources"]} == {item_id}
            assert model.answers == [item_id]
            assert client.get(request_path, headers=outsider).status_code == 404
            assert (
                client.get(
                    f"/api/legal/conversations/{chat_id}",
                    headers=outsider,
                ).status_code
                == 404
            )
            readable = client.get(f"/api/library/items/{item_id}", headers=reader)
            assert readable.status_code == 200 and STATEMENT in readable.json()["content"]
            repeated = client.post("/api/legal/chat", json=payload, headers=reader)
            assert repeated.status_code == 200, repeated.text
            assert repeated.json()["cached"] is True
            assert repeated.json()["result"]["sources"] == answer["sources"]
            assert model.answers == [item_id], "Replay must use persisted API results."
            assert client.get("/health").json()["service"] == "lunar-api"
            assert "DATABASE_URL" not in ai.state.context.settings.values
            stop_ai()
            assert client.get("/health").status_code == 200
            state = client.get("/api/legal/state", headers=reader)
            assert state.status_code == 200, state.text
            assert [row["id"] for row in state.json()["conversations"]] == [chat_id]
            assert (
                client.get("/api/legal/ai-status", headers=reader).json()["status"] == "unavailable"
            )
            assert (
                client.get(
                    f"/api/library/items/{item_id}",
                    headers=reader,
                ).json()["content"]
                == readable.json()["content"]
            )
            assert (
                client.get(
                    f"/api/legal/conversations/{chat_id}",
                    headers=reader,
                ).status_code
                == 200
            )
            offline_replay = client.post("/api/legal/chat", json=payload, headers=reader)
            assert offline_replay.status_code == 200, offline_replay.text
            assert offline_replay.json()["cached"] is True
            assert offline_replay.json()["result"]["sources"] == answer["sources"]
            failed = client.post(
                "/api/legal/chat",
                json={**payload, "requestId": str(uuid4()), "message": "介绍一下交付条件"},
                headers=reader,
            )
            assert failed.status_code == 503, failed.text
            assert model.answers == [item_id]
