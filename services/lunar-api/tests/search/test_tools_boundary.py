"""Real process MCP boundary, transport failures and catalog recovery semantics."""

from tests.search import recorded_executions

import asyncio
import importlib.util
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from lunar_api.search.api import create_app
from lunar_api.search.core.protocol import ServiceError
from lunar_api.search.infrastructure.tools_client import ToolsClient
from lunar_api.search.search.agent import SearchAgent
from lunar_api.search.search.tools import BASE_SKILL, task_for

from tests.search import test_agent as fixtures
from tests.search.test_workflow import summary_for
from tests.search.tools_service import ToolsServer


class ToolsBoundaryTests(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = fixtures.BusinessTests.asyncTearDown

    async def asyncSetUp(self):
        await fixtures.BusinessTests.asyncSetUp(self)
        self.tools = ToolsServer().start()
        self.addCleanup(self.tools.close)
        await self.bind_tools()

    async def bind_tools(self, timeout=2):
        await self.client.aclose()
        self.remote = ToolsClient(url=self.tools.url, timeout=timeout)
        self.app = create_app(self.repository, self.provider, tools_client=self.remote)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app),
            base_url="http://127.0.0.1:4321",
            headers={"Origin": "http://127.0.0.1:5100"},
        )

    def payload(self):
        chat = self.repository.create_conversation()
        return {
            "conversationId": chat["id"],
            "requestId": str(uuid4()),
            "message": "纽约州2024年以后的合同交付资料。",
        }

    async def test_agent_calls_the_separate_http_capability_and_keeps_real_trace(self):
        response = await self.client.post("/api/legal/search", json={"taskId": "ny-delivery"})
        self.assertEqual(response.status_code, 200, response.text)
        value = response.json()
        self.assertEqual(
            [item["operation"] for item in self.tools.calls()], ["search", "get", "get"]
        )
        self.assertEqual(
            [step["kind"] for step in value["trace"]],
            ["search_documents", "open_documents", "compose_summary"],
        )
        self.assertEqual(
            value["trace"][0]["input"],
            {
                "query": '"合同" AND "交付"',
                "filters": {},
                "limit": 2,
                "engine": "SQLite FTS5",
            },
        )
        self.assertEqual(value["sources"], value["trace"][1]["output"]["documents"])
        state = (await self.client.get("/api/legal/state")).json()
        self.assertTrue(state["toolService"]["online"])
        self.assertEqual(value["catalogFingerprint"], state["catalogFingerprint"])
        self.assertEqual(value["runtimeVersion"], state["runtimeVersion"])
        self.assertFalse(
            value["evaluation"]["passed"],
            "unbound baseline must still fail its scope evaluation",
        )
        for package in ("lunar_tools", "legal_tools", "legal_tools_mcp"):
            self.assertIsNone(importlib.util.find_spec(package))

    async def test_tools_offline_preserves_history_and_complete_cache_but_blocks_new_models(
        self,
    ):
        payload = self.payload()
        complete = await self.client.post("/api/legal/chat", json=payload)
        self.assertEqual(complete.status_code, 200, complete.text)
        original = complete.json()
        online = (await self.client.get("/api/legal/state")).json()
        calls = len(self.provider.calls)
        self.tools.stop()
        state = await self.client.get("/api/legal/state")
        self.assertEqual(state.status_code, 200)
        self.assertFalse(state.json()["toolService"]["online"])
        self.assertIsNone(state.json()["runtimeVersion"])
        self.assertEqual(
            state.json()["localRuntimeVersion"], online["localRuntimeVersion"]
        )
        history = await self.client.get(
            "/api/legal/conversations/" + payload["conversationId"]
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()["messages"]), 2)
        cached = await self.client.post("/api/legal/chat", json=payload)
        self.assertEqual(cached.status_code, 200, cached.text)
        self.assertEqual(cached.json()["result"], original["result"])
        self.assertTrue(cached.json()["cached"])
        rejected = await self.client.post("/api/legal/chat", json=self.payload())
        self.assertEqual(rejected.status_code, 503, rejected.text)
        self.assertEqual(
            len(self.provider.calls),
            calls,
            "offline tools must block even the understanding model",
        )

    async def test_tool_timeout_is_saved_and_same_identity_restart_can_resume_without_reunderstanding(
        self,
    ):
        await self.bind_tools(timeout=0.3)
        self.tools.update(delay_operation="search", delay_seconds=2)
        payload = self.payload()
        response = await self.client.post("/api/legal/chat", json=payload)
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(
            self.repository.run(payload["requestId"])["status"], "interrupted"
        )
        self.assertEqual(len(self.provider.calls), 1)
        self.tools.stop()
        self.tools.update(delay_operation=None)
        self.tools.start()
        await self.bind_tools()
        state = await self.client.get(
            "/api/legal/chat/requests/" + payload["requestId"] + "/run"
        )
        self.assertTrue(state.json()["resumable"], state.text)
        self.assertEqual(
            len(self.provider.calls), 1, "GET status cannot invoke a model"
        )
        resumed = await self.client.post(
            "/api/legal/chat/requests/" + payload["requestId"] + "/resume", json={}
        )
        self.assertEqual(resumed.status_code, 200, resumed.text)
        self.assertEqual(resumed.json()["result"]["id"], payload["requestId"])
        self.assertEqual(len(resumed.json()["conversation"]["messages"]), 2)
        self.assertEqual(
            len(self.provider.calls),
            2,
            "only the unfinished summary may call the model",
        )

    async def test_cancelling_a_blocked_mcp_request_stays_cancelled_and_never_auto_resumes(
        self,
    ):
        self.tools.update(delay_operation="search", delay_seconds=2)
        payload = self.payload()
        request = asyncio.create_task(self.client.post("/api/legal/chat", json=payload))
        try:
            for _ in range(200):
                if self.tools.calls():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(
                self.tools.calls(), "the real remote search must have started"
            )
            request.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await request
        finally:
            if not request.done():
                request.cancel()
            await asyncio.gather(request, return_exceptions=True)
        self.assertEqual(
            self.repository.run(payload["requestId"])["status"], "cancelled"
        )
        status = await self.client.get(
            "/api/legal/chat/requests/" + payload["requestId"] + "/run"
        )
        self.assertFalse(status.json()["resumable"])
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(len(self.tools.calls()), 1)

    async def test_killing_tools_during_search_is_interrupted_transport_failure_not_user_cancel(
        self,
    ):
        self.tools.update(delay_operation="search", delay_seconds=10)
        payload = self.payload()
        request = asyncio.create_task(self.client.post("/api/legal/chat", json=payload))
        try:
            for _ in range(200):
                if self.tools.calls():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(self.tools.calls())
            self.tools.stop()
            response = await asyncio.wait_for(request, 5)
        finally:
            if not request.done():
                request.cancel()
            await asyncio.gather(request, return_exceptions=True)
        self.assertEqual(response.status_code, 503, response.text)
        self.assertEqual(
            self.repository.run(payload["requestId"])["status"], "interrupted"
        )
        self.assertEqual(len(self.provider.calls), 1)
        self.tools.update(delay_operation=None)
        self.tools.start()
        resumed = await self.client.post(
            "/api/legal/chat/requests/" + payload["requestId"] + "/resume", json={}
        )
        self.assertEqual(resumed.status_code, 200, resumed.text)
        self.assertEqual(len(resumed.json()["conversation"]["messages"]), 2)
        self.assertEqual(len(self.provider.calls), 2)

    async def test_catalog_change_on_restart_refuses_saved_recovery_before_any_model_call(
        self,
    ):
        payload = self.payload()
        with patch.object(
            self.repository,
            "finish_turn",
            side_effect=OSError("planned commit interruption"),
        ):
            response = await self.client.post("/api/legal/chat", json=payload)
        self.assertEqual(response.status_code, 503, response.text)
        original = (await self.client.get("/api/legal/state")).json()
        calls = len(self.provider.calls)
        self.tools.stop()
        self.tools.update(variant="changed evidence after restart")
        self.tools.start()
        changed = (await self.client.get("/api/legal/state")).json()
        self.assertNotEqual(
            changed["catalogFingerprint"], original["catalogFingerprint"]
        )
        self.assertNotEqual(changed["runtimeVersion"], original["runtimeVersion"])
        self.assertEqual(
            changed["localRuntimeVersion"], original["localRuntimeVersion"]
        )
        status = await self.client.get(
            "/api/legal/chat/requests/" + payload["requestId"] + "/run"
        )
        self.assertFalse(status.json()["resumable"])
        refused = await self.client.post(
            "/api/legal/chat/requests/" + payload["requestId"] + "/resume", json={}
        )
        self.assertEqual(refused.status_code, 409, refused.text)
        self.assertEqual(len(self.provider.calls), calls)
        self.assertEqual(
            self.repository.run(payload["requestId"])["status"], "interrupted"
        )

    async def test_capability_error_is_terminal_not_a_transport_retry(self):
        self.tools.update(error_operation="search")
        payload = self.payload()
        response = await self.client.post("/api/legal/chat", json=payload)
        self.assertEqual(response.status_code, 502, response.text)
        self.assertEqual(self.repository.run(payload["requestId"])["status"], "failed")
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(len(self.tools.calls()), 1)
        self.tools.update(error_operation=None)
        recovered = await self.client.post("/api/legal/chat", json=self.payload())
        self.assertEqual(recovered.status_code, 200, recovered.text)

    async def test_complete_graph_checkpoint_survives_final_manifest_outage_without_repeating_work(
        self,
    ):
        complete = self.provider.complete

        async def stop_tools_after_summary(messages):
            raw = await complete(messages)
            if "意图路由器" not in messages[0]["content"]:
                self.tools.stop()
            return raw

        self.provider.complete = stop_tools_after_summary
        payload = self.payload()
        response = await self.client.post("/api/legal/chat", json=payload)
        self.assertEqual(response.status_code, 503, response.text)
        run = self.repository.run(payload["requestId"])
        self.assertEqual(run["status"], "interrupted")
        checkpoint = await self.app.state.search.agent.snapshot(payload["requestId"])
        self.assertEqual(checkpoint.next, ())
        self.assertIn("summary", checkpoint.values)
        self.assertIn("evaluation", checkpoint.values)
        model_calls = len(self.provider.calls)
        tool_calls = self.tools.calls()
        self.assertEqual(model_calls, 2)
        self.tools.start()
        status = await self.client.get(
            "/api/legal/chat/requests/" + payload["requestId"] + "/run"
        )
        self.assertTrue(status.json()["resumable"], status.text)
        with patch.object(
            self.provider,
            "complete",
            side_effect=AssertionError("Committed models cannot repeat"),
        ):
            resumed = await self.client.post(
                "/api/legal/chat/requests/" + payload["requestId"] + "/resume", json={}
            )
        self.assertEqual(resumed.status_code, 200, resumed.text)
        result = resumed.json()
        self.assertEqual(result["result"]["id"], payload["requestId"])
        self.assertEqual(result["result"]["summary"], checkpoint.values["summary"])
        self.assertEqual(len(result["conversation"]["messages"]), 2)
        self.assertEqual(len(self.provider.calls), model_calls)
        self.assertEqual(
            self.tools.calls(),
            tool_calls,
            "search/get calls must not repeat after the final checkpoint",
        )

    async def test_catalog_change_during_summary_is_rejected_before_result_commit(self):
        skill = json.loads(json.dumps(BASE_SKILL))
        skill["steps"][0]["bindConstraints"] = True

        async def change_catalog(messages):
            self.tools.stop()
            self.tools.update(variant="changed during model work")
            self.tools.start()
            return summary_for(messages)

        with self.assertRaises(ServiceError) as raised:
            await SearchAgent(tools_client=self.remote).execute(
                task_for("ny-delivery"), skill, change_catalog
            )
        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(recorded_executions(self.repository), [])
