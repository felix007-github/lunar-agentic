import asyncio
import json
import socket
import threading
import time
from pathlib import Path

import httpx
import uvicorn

from lunar_api.studio.core.config import Settings
from lunar_api.studio.services.chat.service import ChatService
from tests.factories import studio_app as create_app
from tests.studio.fakes import MemoryChatStore


def test_real_tcp_disconnect_cancels_generation_and_persists_stopped_state():
    store = MemoryChatStore()
    started, cancelled, stopped = threading.Event(), threading.Event(), threading.Event()

    class Provider:
        id = "disconnect-test"

        async def respond(self, request, emit=None):
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise

    store.on_save = lambda message: stopped.set() if message["status"] == "stopped" else None
    app = create_app(
        Settings(_env_file=None, ai_provider="none", retrieval_provider="none"),
        provider=Provider(),
        chat_service=ChatService(store),
    )
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    root = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(app, log_level="critical", timeout_graceful_shutdown=3))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        for _ in range(150):
            if server.started:
                break
            time.sleep(0.02)
        assert server.started
        body = json.loads((Path(__file__).parents[1] / "fixtures/edit-v1.json").read_text("utf-8"))[
            "createRequest"
        ]
        with httpx.Client(timeout=5) as client:
            response = client.put(
                root + "/api/ai-editor/documents/document-1/turns/turn-1",
                json={"instruction": body["instruction"]},
            )
            assert response.status_code == 200
            with client.stream(
                "POST",
                root + "/api/ai-editor/chat",
                json=body,
                headers={"accept": "text/event-stream", "x-chat-turn-id": "turn-1"},
            ) as response:
                assert response.status_code == 200
                assert started.wait(2)
                for line in response.iter_lines():
                    if line.startswith("data:"):
                        break
            assert cancelled.wait(3)
            assert stopped.wait(3)
            assert store.messages[("document-1", "turn-1-assistant")]["status"] == "stopped"
    finally:
        server.should_exit = True
        thread.join(5)
        listener.close()
        assert not thread.is_alive()
