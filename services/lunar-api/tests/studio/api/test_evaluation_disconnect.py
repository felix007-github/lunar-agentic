"""Actual loopback HTTP on both sides of the evaluator cancellation boundary."""

import json
import socket
import threading
import time

import httpx
import uvicorn

from lunar_api.studio.app import create_app
from tests.studio.unit.test_evaluations import body, config, summary


def launch(app, *, lifespan="auto"):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    root = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            log_level="critical",
            timeout_graceful_shutdown=2,
            lifespan=lifespan,
        )
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    for _ in range(150):
        if server.started:
            break
        time.sleep(0.02)
    assert server.started
    return root, server, thread, listener


def stop(item):
    _, server, thread, listener = item
    server.should_exit = True
    thread.join(5)
    listener.close()
    assert not thread.is_alive()


def test_gateway_tcp_evidence_and_client_disconnect_cancel_outbound_request(tmp_path):
    started, disconnected = threading.Event(), threading.Event()
    requests = []

    async def gateway(scope, receive, send):
        chunks = []
        while True:
            event = await receive()
            chunks.append(event.get("body", b""))
            if not event.get("more_body"):
                break
        value = json.loads(b"".join(chunks))
        requests.append(value)
        assert scope["path"] == "/v1/chat/completions"
        if "delayed fixture" in value["messages"][1]["content"]:
            started.set()
            while (await receive())["type"] != "http.disconnect":
                pass
            disconnected.set()
            return
        encoded = json.dumps(
            {
                "choices": [{"message": {"content": summary()}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 5, "total_tokens": 13},
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": encoded})

    remote = launch(gateway, lifespan="off")
    settings = config(data_dir=tmp_path / "data")
    settings = settings.model_copy(
        update={
            "ai_gateway_endpoint": settings.ai_gateway_endpoint.__class__(remote[0] + "/v1"),
        }
    )
    app = create_app(settings)
    service = launch(app)
    try:
        value = body(settings)
        with httpx.Client(timeout=5, trust_env=False) as client:
            result = client.post(
                service[0] + "/internal/evaluations/execute",
                json=value,
                headers={"x-agent-service": "rsi-memory"},
            )
            assert result.status_code == 200 and result.json()["status"] == "completed"
            assert result.json()["metrics"]["totalTokens"] == 13
        value["executionId"] = "tcp-disconnect"
        value["variant"]["prompt"] = "Produce an English summary; delayed fixture."
        encoded = json.dumps(value).encode()
        port = service[3].getsockname()[1]
        with socket.create_connection(("127.0.0.1", port), timeout=3) as connection:
            connection.sendall(
                f"POST /internal/evaluations/execute HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                f"X-Agent-Service: rsi-memory\r\nContent-Type: application/json\r\n"
                f"Content-Length: {len(encoded)}\r\n\r\n".encode()
                + encoded
            )
            assert started.wait(3)
        assert disconnected.wait(3), "Disconnect must close the real in-flight Gateway HTTP request"
        assert len(requests) == 2
        assert all(item["model"] == "candidate-model" for item in requests)
        assert app.state.studio.provider.client.settings.ai_model == "online-model"
        assert not (tmp_path / "data" / "runs.sqlite3").exists()
    finally:
        stop(service)
        stop(remote)
