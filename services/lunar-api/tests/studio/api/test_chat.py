import asyncio
import json
from pathlib import Path

from lunar_api.studio.core.config import Settings
from lunar_api.studio.services.chat.history import conversation_from_history
from lunar_api.studio.services.chat.service import ChatService
from lunar_api.studio.services.gateway.provider import GatewayProvider
from tests.database import TestClient
from tests.factories import studio_app as create_app
from tests.studio.fakes import MemoryChatStore, StreamingModel

ROOT = "/api/ai-editor/documents/document-1"
BODY = json.loads((Path(__file__).parents[1] / "fixtures/edit-v1.json").read_text("utf-8"))[
    "createRequest"
]


def settings():
    return Settings(_env_file=None, retrieval_provider="none", ai_provider="none")


def test_history_turn_stream_proposal_and_idempotent_outcomes():
    store = MemoryChatStore()
    model = StreamingModel(
        json.dumps(
            {"kind": "replace_selection", "replacementText": "Gamma", "summary": "Change Beta"}
        )
    )
    app = create_app(settings(), provider=GatewayProvider(model), chat_service=ChatService(store))
    with TestClient(app) as client:
        for _ in range(2):
            assert (
                client.put(
                    ROOT + "/turns/turn-1", json={"instruction": BODY["instruction"]}
                ).status_code
                == 200
            )
        conflict = client.put(ROOT + "/turns/turn-1", json={"instruction": "Another instruction"})
        assert conflict.status_code == 409 and len(store.messages) == 1
        result = client.post(
            "/api/ai-editor/chat",
            json=BODY,
            headers={"accept": "text/event-stream", "x-chat-turn-id": "turn-1"},
        )
        assert result.status_code == 200
        assert "event: progress" in result.text and "event: result" in result.text
        assert "event: message-delta" not in result.text
        data = [
            json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")
        ]
        terminal = next(item for item in data if item.get("kind") == "proposal")
        assert (
            terminal["proposal"]["operations"][0]["target"] == BODY["context"]["selection"]["range"]
        )
        saved = store.messages[("document-1", "turn-1-assistant")]
        assert saved["status"] == "pending" and "operations" not in saved["metadata_json"]
        assert store.messages[("document-1", "turn-1-user")]["status"] == "complete"
        assert (
            json.loads(model.requests[0][1]["content"])["previousConversation"]["exchanges"] == []
        )
        outcome = {"outcome": "accepted", "proposalId": terminal["proposal"]["proposalId"]}
        wrong = client.post(ROOT + "/turns/turn-1/outcome", json={**outcome, "proposalId": "wrong"})
        assert wrong.status_code == 409
        for _ in range(2):
            assert client.post(ROOT + "/turns/turn-1/outcome", json=outcome).status_code == 200
        assert len(store.messages) == 3
        assert (
            client.post(
                ROOT + "/turns/turn-1/outcome", json={**outcome, "outcome": "rejected"}
            ).status_code
            == 409
        )
        assert (
            client.post(
                ROOT + "/turns/turn-1/outcome", json={"outcome": "complete", "content": "forged"}
            ).status_code
            == 400
        )
        history = client.get(ROOT + "/messages").json()
        assert history["items"][-1]["status"] == "complete"
        assert conversation_from_history(history)["exchanges"][0]["outcome"] == "accepted"
        assert (
            client.get("/api/ai-editor/documents/another-document/messages").json()["items"] == []
        )


def test_direct_scope_answer_streams_only_text_and_is_saved_before_result():
    store = MemoryChatStore()
    model = StreamingModel('{"kind":"message","message":"Hello 😀!"}')
    body = {**BODY, "requestMode": "scope-resolution"}
    with TestClient(
        create_app(settings(), provider=GatewayProvider(model), chat_service=ChatService(store))
    ) as client:
        client.put(ROOT + "/turns/turn-1", json={"instruction": body["instruction"]})
        result = client.post(
            "/api/ai-editor/chat",
            json=body,
            headers={"accept": "text/event-stream", "x-chat-turn-id": "turn-1"},
        )
        events = [
            json.loads(line[6:]) for line in result.text.splitlines() if line.startswith("data: ")
        ]
        assert "".join(event.get("delta", "") for event in events) == "Hello 😀!"
        assert events[-1]["kind"] == "message" and len(model.requests) == 1
        assert store.messages[("document-1", "turn-1-assistant")]["status"] == "complete"
        asyncio.run(ChatService(store).report("document-1", "turn-1", {"outcome": "stopped"}))
        assert store.messages[("document-1", "turn-1-assistant")]["content"] == "Hello 😀!"


def test_storage_failure_emits_error_and_never_success():
    store = MemoryChatStore()

    class Provider:
        id = "test"

        async def respond(self, request, emit=None):
            store.fail = True
            return {"kind": "message", "message": "Not saved"}

    with TestClient(
        create_app(settings(), provider=Provider(), chat_service=ChatService(store))
    ) as client:
        client.put(ROOT + "/turns/turn-1", json={"instruction": BODY["instruction"]})
        result = client.post(
            "/api/ai-editor/chat",
            json=BODY,
            headers={"accept": "text/event-stream", "x-chat-turn-id": "turn-1"},
        )
        assert "chat-storage-unavailable" in result.text and "event: result" not in result.text
        assert len(store.messages) == 1


def test_chat_preflight_validation_and_header_boundaries():
    with TestClient(create_app(settings(), chat_service=ChatService(MemoryChatStore()))) as client:
        for path, method, headers in (
            (ROOT + "/turns/turn-1", "PUT", "content-type"),
            ("/api/ai-editor/chat", "POST", "content-type,x-chat-turn-id"),
        ):
            result = client.options(
                path,
                headers={
                    "origin": "http://localhost:5100",
                    "access-control-request-method": method,
                    "access-control-request-headers": headers,
                },
            )
            assert (
                result.status_code == 200
                and method in result.headers["access-control-allow-methods"]
            )
        assert (
            client.post(
                "/api/ai-editor/chat", json=BODY, headers={"x-chat-turn-id": "bad id"}
            ).status_code
            == 400
        )
        result = client.post(
            "/api/ai-editor/chat", json=BODY, headers={"x-chat-turn-id": "unknown"}
        )
        assert result.status_code == 409
        independent = {**BODY, "requestId": "independent-request"}
        assert client.post("/api/ai-editor/chat", json=independent).status_code == 503
