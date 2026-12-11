"""Changing the AI worker never silently changes a saved Search execution."""

import asyncio
import json
from contextlib import AsyncExitStack
from uuid import uuid4

import httpx
from lunar_ai.app import create_app as create_ai_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings as AISettings

from lunar_api.integrations.search.provider import Provider
from tests.applications.search import create_app
from tests.database import Repository

TOKEN = "remote-ai-identity-integration-token-012345"


class Router(httpx.AsyncBaseTransport):
    def __init__(self, app):
        self.app = app
        self.offline = False
        self.requests = 0
        self.switch = None

    async def handle_async_request(self, request):
        self.requests += 1
        if self.offline:
            raise httpx.ConnectError("AI fixture is offline", request=request)
        if self.switch and json.loads(request.content)["operation"] == self.switch[0]:
            self.app = self.switch[1]
            self.switch = None
        return await httpx.ASGITransport(app=self.app).handle_async_request(request)


async def environment(stack, tmp_path):
    calls = []

    def model(request):
        payload = json.loads(request.content)
        calls.append(payload["model"])
        answer = {"mode": "reply", "content": "你好，可以继续提问。"}
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}]},
        )

    upstream = await stack.enter_async_context(
        httpx.AsyncClient(transport=httpx.MockTransport(model))
    )

    async def worker(name):
        app = create_ai_app(
            AISettings(
                env_file=tmp_path / "empty.env",
                environ={
                    "LUNAR_AI_TOKEN": TOKEN,
                    "AI_GATEWAY_ENDPOINT": "https://model.test/v1",
                    "AI_GATEWAY_TENANT_KEY": "provider-private-key",
                    "AI_MODEL": name,
                },
            ),
            overrides={"http_client": upstream},
        )
        await stack.enter_async_context(app.router.lifespan_context(app))
        return app

    first = await worker("model-one")
    second = await worker("model-two")
    router = Router(first)
    transport = await stack.enter_async_context(httpx.AsyncClient(transport=router))
    rpc = AIClient("http://worker.test", TOKEN, client=transport)
    provider = Provider({}, ai_client=rpc)
    repository = Repository(tmp_path / "search")
    api = create_app(repository, provider=provider)
    browser = await stack.enter_async_context(
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=api),
            base_url="http://127.0.0.1:4321",
            headers={"Origin": "http://127.0.0.1:5100"},
        )
    )
    return browser, repository, provider, router, second, calls


def test_new_turn_uses_actual_remote_model_and_completed_results_work_offline(tmp_path):
    async def scenario():
        async with AsyncExitStack() as stack:
            client, _repository, provider, router, second, calls = await environment(
                stack, tmp_path
            )
            chat = (await client.post("/api/legal/conversations", json={})).json()["id"]
            payload = {"conversationId": chat, "message": "你好", "requestId": str(uuid4())}
            first = await client.post("/api/legal/chat", json=payload)
            assert first.status_code == 200, first.text
            assert first.json()["result"]["model"]["model"] == "model-one"
            router.app = second
            next_turn = await client.post(
                "/api/legal/chat", json={**payload, "requestId": str(uuid4())}
            )
            assert next_turn.status_code == 200, next_turn.text
            assert next_turn.json()["result"]["model"]["model"] == "model-two"
            assert calls == ["model-one", "model-two"]
            assert provider.ai_identity is None and provider.model == ""
            before = router.requests
            router.offline = True
            repeated = await client.post("/api/legal/chat", json=payload)
            assert repeated.status_code == 200, repeated.text
            assert repeated.json()["cached"] is True
            history = await client.get(f"/api/legal/conversations/{chat}")
            assert history.status_code == 200, history.text
            assert router.requests == before

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)


def test_worker_change_between_planning_and_model_call_fails_without_paid_call(tmp_path):
    async def scenario():
        async with AsyncExitStack() as stack:
            client, repository, _provider, router, second, calls = await environment(
                stack, tmp_path
            )
            router.switch = ("search.plan_messages", second)
            chat = (await client.post("/api/legal/conversations", json={})).json()["id"]
            request_id = str(uuid4())
            result = await client.post(
                "/api/legal/chat",
                json={
                    "conversationId": chat,
                    "requestId": request_id,
                    "message": "你好",
                },
            )
            assert result.status_code == 409, result.text
            assert calls == []
            assert repository.execution(request_id)["calls"] == 0
            assert repository.conversation(chat)["messages"][-1]["status"] == "failed"
            retry = await client.post(
                "/api/legal/chat",
                json={
                    "conversationId": chat,
                    "requestId": str(uuid4()),
                    "message": "你好",
                },
            )
            assert retry.status_code == 200, retry.text
            assert retry.json()["result"]["model"]["model"] == "model-two"

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)


def test_history_remains_available_while_ai_status_probe_times_out(tmp_path):
    async def scenario():
        async with AsyncExitStack() as stack:
            client, _repository, _provider, router, _second, calls = await environment(
                stack, tmp_path
            )
            chat = (await client.post("/api/legal/conversations", json={})).json()["id"]
            started = asyncio.Event()

            async def stalled_worker(_scope, _receive, _send):
                started.set()
                await asyncio.Future()

            router.app = stalled_worker
            async with asyncio.TaskGroup() as tasks:
                probe = tasks.create_task(client.get("/api/legal/ai-status"))
                await asyncio.wait_for(started.wait(), timeout=1)
                state = await client.get("/api/legal/state")
                assert state.status_code == 200, state.text
                assert [row["id"] for row in state.json()["conversations"]] == [chat]
                history = await client.get(f"/api/legal/conversations/{chat}")
                assert history.status_code == 200, history.text
                assert not probe.done()
                assert router.requests == 1
                response = await asyncio.wait_for(probe, timeout=3)
                assert response.status_code == 200, response.text
                assert response.json()["status"] == "unavailable"
            assert calls == []

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)


def test_reachable_worker_with_no_model_reports_unconfigured(tmp_path):
    async def scenario():
        async with AsyncExitStack() as stack:
            client, _repository, _provider, router, _second, calls = await environment(
                stack, tmp_path
            )
            router.app = create_ai_app(
                AISettings(env_file=tmp_path / "empty.env", environ={"LUNAR_AI_TOKEN": TOKEN})
            )
            response = await client.get("/api/legal/ai-status")
            assert response.status_code == 200, response.text
            assert response.json()["status"] == "unconfigured"
            assert calls == []

    asyncio.run(scenario(), loop_factory=asyncio.SelectorEventLoop)
