import copy
import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

from lunar_api.loop.ai.agent import Agent
from lunar_api.loop.ai.provider import Provider
from lunar_api.loop.api.application import create_app
from lunar_api.loop.memory.context import build_messages, retrieve, runtime_policy
from lunar_api.loop.storage.store import Store
from lunar_api.loop.core.protocol import ServiceError, iter_events, parse_object, validate_judgment, validate_lesson

LESSON = {"title": "简短回答", "lesson": "解释概念先给一句结论，再列三个简短要点。",
          "rationale": "用户明确要求。", "type": "preference", "scope": "global", "tags": ["解释"]}


def memory(identifier, **fields):
    return {**LESSON, "id": identifier, "active": True, "conversationId": "c1",
            "createdAt": "2026-11-05T00:00:00Z", "governanceVersion": 1, "key": "response.length",
            "conditions": ["解释"], "expiresAt": "2099-01-01T00:00:00Z", **fields}


class MemoryTests(unittest.TestCase):
    def test_live_policy_does_not_expose_other_conversation_rules(self):
        live = runtime_policy([memory("public"), memory("private", scope="conversation")], [], "c2", 7)
        self.assertEqual([m["id"] for m in live["memoryStates"]], ["public"])
        self.assertEqual(live["version"], 7)

    def test_current_request_stays_after_live_policy_and_history_is_preserved(self):
        history = [{"role": "user", "content": "以后用三点式"},
                   {"role": "assistant", "content": "好的"},
                   {"role": "user", "content": "本次按刚才的格式回答"}]
        messages = build_messages(history, [], runtime_policy([], [], "c", 9))
        self.assertIn("以后用三点式", str(messages[:-2]))
        self.assertIn('"version": 9', messages[-2]["content"])
        self.assertEqual(messages[-1], history[-1])

    def test_scope_activation_and_relevance(self):
        found = retrieve([memory("global"), memory("off", active=False),
                          memory("private", scope="conversation"),
                          memory("irrelevant", type="strategy", title="cooking",
                                 lesson="boil pasta", tags=["cooking"], conditions=["cooking"])], "请解释 RAG", "c2")
        self.assertEqual([item["id"] for item in found], ["global"])
        self.assertEqual(len(retrieve([memory("local", scope="conversation")], "解释", "c1")), 1)

    def test_context_excludes_incomplete_and_supports_no_memory(self):
        history = [{"role": "user", "content": "hello"},
                   {"role": "assistant", "content": "partial", "status": "failed"}]
        self.assertEqual(len(build_messages(history, [])), 2)
        self.assertNotIn("partial", str(build_messages(history, [])))
        self.assertIn(LESSON["lesson"], build_messages(history, [memory("m1")])[1]["content"])

    def test_model_output_validation(self):
        self.assertEqual(validate_lesson(LESSON), LESSON)
        for invalid in ({**LESSON, "scope": "other-user"}, {**LESSON, "tags": ["x"] * 9}):
            with self.assertRaises(ServiceError):
                validate_lesson(invalid)
        self.assertEqual(parse_object('```json\n{"ok":true}\n```'), {"ok": True})
        with self.assertRaises(ServiceError):
            parse_object("bad JSON")

    def test_judgment_blind_order_and_regression(self):
        score = {"scoreA": 9, "scoreB": 4, "constraintsA": True,
                 "constraintsB": False, "reason": "A 符合反馈。"}
        self.assertTrue(validate_judgment(score, True)["passed"])
        self.assertFalse(validate_judgment(score, False)["passed"])
        self.assertFalse(validate_judgment({**score, "scoreB": 9}, True)["passed"])
        self.assertFalse(validate_judgment({**score, "constraintsA": False}, True)["passed"])
        with self.assertRaises(ServiceError):
            validate_judgment({**score, "scoreA": True}, True)


class FakeAI:
    def __init__(self):
        self.calls = []

    def public(self):
        return {"configured": True, "model": "test-model"}

    async def reflect(self, task, answer, feedback):
        return copy.deepcopy(LESSON)

    async def judge(self, task, feedback, before, after):
        return {"before": 3, "after": 9, "reason": "更符合用户反馈。",
                "constraintsSatisfied": True, "passed": True}

    async def generate(self, messages):
        self.calls.append(copy.deepcopy(messages))
        yield "delta", {"text": "测试回答"}
        yield "done", {"text": "测试回答", "model": "test-model"}


def decode_events(response):
    return [(block.splitlines()[0][7:], json.loads(block.split("data: ", 1)[1]))
            for block in response.text.strip().split("\n\n")]


class BackendTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary_root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        temporary_root.mkdir(parents=True, exist_ok=True)
        self.directory = temporary_root / str(uuid4())
        self.directory.mkdir()
        self.store = Store(self.directory)
        self.ai = FakeAI()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.store, self.ai)),
                                       base_url="http://127.0.0.1:4319",
                                       headers={"Origin": "http://127.0.0.1:5100"})

    async def asyncTearDown(self):
        await self.client.aclose()
        expected_root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.assertEqual(self.directory.resolve().parent, expected_root.resolve())
        shutil.rmtree(self.directory)

    async def test_delete_proposals_preserves_memories_and_persists(self):
        chat_id = self.store.state["conversations"][0]["id"]
        self.store.state["proposals"] = [
            {"id": "automatic", "conversationId": chat_id, "automatic": True},
            {"id": "manual", "conversationId": chat_id, "activated": True},
        ]
        self.store.state["memories"] = [memory("kept", conversationId=chat_id, sourceProposalId="manual")]
        memories = copy.deepcopy(self.store.state["memories"])
        chats = copy.deepcopy(self.store.state["conversations"])
        for identifier in ("automatic", "manual"):
            response = await self.client.delete(f"/api/rsi/proposals/{identifier}")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(identifier, [p["id"] for p in response.json()["proposals"]])
            self.assertEqual(self.store.state["memories"], memories)
            self.assertEqual(self.store.state["conversations"], chats)
            self.assertEqual(Store(self.directory).state, self.store.state)

    async def test_delete_missing_or_busy_proposal_preserves_state(self):
        before = copy.deepcopy(self.store.state)
        self.assertEqual((await self.client.delete("/api/rsi/proposals/missing")).status_code, 404)
        async with self.store.lock:
            self.assertEqual((await self.client.delete("/api/rsi/proposals/missing")).status_code, 409)
        self.assertEqual(self.store.state, before)

    async def test_chat_learn_activate_cross_conversation_and_reload(self):
        chat = (await self.client.post("/api/rsi/conversations")).json()["conversation"]
        response = await self.client.post("/api/rsi/chat", json={"conversationId": chat["id"], "message": "解释 RAG"})
        events = decode_events(response)
        self.assertEqual([kind for kind, _ in events], ["start", "delta", "done"])
        answer = events[-1][1]["assistant"]
        response = await self.client.post("/api/rsi/learn", json={"conversationId": chat["id"],
                                         "messageId": answer["id"], "feedback": "以后简短回答。"})
        proposal = decode_events(response)[-1][1]["proposal"]
        self.assertEqual(proposal["evidence"]["quote"], "以后简短回答。")
        self.assertEqual(proposal["evidence"]["kind"], "inferred")
        self.assertNotIn(LESSON["lesson"], str(self.ai.calls[0]))
        self.assertIn(LESSON["lesson"], str(self.ai.calls[1]))
        activated = await self.client.post("/api/rsi/activate", json={"proposalId": proposal["id"]})
        identifier = activated.json()["memories"][0]["id"]
        self.assertEqual(activated.json()["memories"][0]["evidence"], proposal["evidence"])
        self.assertEqual((await self.client.post("/api/rsi/activate", json={"proposalId": proposal["id"]})).status_code, 409)
        next_chat = (await self.client.post("/api/rsi/conversations")).json()["conversation"]
        response = await self.client.post("/api/rsi/chat", json={"conversationId": next_chat["id"], "message": "解释 Agent"})
        self.assertIn(identifier, decode_events(response)[-1][1]["assistant"]["memoryIds"])
        self.assertEqual(Store(self.directory).state["memories"][0]["id"], identifier)
        self.assertEqual(Store(self.directory).state["memories"][0]["evidence"], proposal["evidence"])
        response = await self.client.post("/api/rsi/chat", json={"conversationId": next_chat["id"], "message": "解释 Agent", "useMemory": False})
        self.assertEqual(decode_events(response)[-1][1]["assistant"]["memoryIds"], [])
        await self.client.delete(f"/api/rsi/memories/{identifier}")
        self.assertEqual(self.store.state["memories"], [])

    async def test_origin_body_validation_and_busy(self):
        self.assertEqual((await self.client.post("/api/rsi/conversations", headers={"Origin": "http://evil.example"})).status_code, 403)
        self.assertEqual((await self.client.post("/api/rsi/chat", content="[]")).status_code, 400)
        await self.store.lock.acquire()
        try:
            self.assertEqual((await self.client.post("/api/rsi/conversations")).status_code, 409)
        finally:
            self.store.lock.release()

    async def test_failed_chat_releases_lock_and_is_not_complete(self):
        async def broken(_messages):
            yield "delta", {"text": "partial"}
            raise ServiceError(502, "upstream failed")
        self.ai.generate = broken
        chat = self.store.state["conversations"][0]
        response = await self.client.post("/api/rsi/chat", json={"conversationId": chat["id"], "message": "hello"})
        self.assertEqual(decode_events(response)[-1][0], "error")
        self.assertEqual(chat["messages"][-1]["status"], "failed")
        self.assertFalse(self.store.lock.locked())

    async def test_delete_conversation_cleans_related_data_and_preserves_global_memory(self):
        removed = self.store.state["conversations"][0]["id"]
        kept = (await self.client.post("/api/rsi/conversations")).json()["conversation"]["id"]
        self.store.state["memories"] = [
            memory("global", conversationId=removed, sourceProposalId="old"),
            memory("local", scope="conversation", conversationId=removed),
            memory("other", scope="conversation", conversationId=kept),
        ]
        self.store.state["proposals"] = [
            {"id": "old", "conversationId": removed},
            {"id": "kept", "conversationId": kept},
        ]
        response = await self.client.delete(f"/api/rsi/conversations/{removed}")
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual([c["id"] for c in result["conversations"]], [kept])
        self.assertEqual([m["id"] for m in result["memories"]], ["global", "other"])
        self.assertIsNone(result["memories"][0]["conversationId"])
        self.assertIsNone(result["memories"][0]["sourceProposalId"])
        self.assertEqual([p["id"] for p in result["proposals"]], ["kept"])
        self.assertEqual(Store(self.directory).state, self.store.state)

    async def test_deleting_last_conversation_creates_a_fresh_empty_one(self):
        removed = self.store.state["conversations"][0]["id"]
        response = await self.client.delete(f"/api/rsi/conversations/{removed}")
        chats = response.json()["conversations"]
        self.assertEqual(len(chats), 1)
        self.assertNotEqual(chats[0]["id"], removed)
        self.assertEqual(chats[0]["messages"], [])

    async def test_delete_missing_or_busy_conversation_does_not_change_state(self):
        before = copy.deepcopy(self.store.state)
        self.assertEqual((await self.client.delete("/api/rsi/conversations/missing")).status_code, 404)
        await self.store.lock.acquire()
        try:
            identifier = before["conversations"][0]["id"]
            self.assertEqual((await self.client.delete(f"/api/rsi/conversations/{identifier}")).status_code, 409)
        finally:
            self.store.lock.release()
        self.assertEqual(self.store.state, before)

    async def test_rejected_candidate_cannot_activate(self):
        self.store.state["proposals"].append({"id": "bad", "judgment": {"passed": False}})
        self.assertEqual((await self.client.post("/api/rsi/activate", json={"proposalId": "bad"})).status_code, 400)
        self.assertEqual(self.store.state["memories"], [])


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_real_wire_and_secret_redaction(self):
        provider = Provider({"AI_GATEWAY_ENDPOINT": "https://example.test/v1",
                             "AI_MODEL": "test", "AI_API_KEY": "test-secret"})

        def handler(request):
            self.assertEqual(request.headers["authorization"], "Bearer test-secret")
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=(
                'data: {"choices":[{"delta":{"content":"你好"},"finish_reason":null}]}\n\n'
                'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                'data: [DONE]\n\n'))
        actual_client = httpx.AsyncClient
        with patch("lunar_api.loop.ai.provider.httpx.AsyncClient", side_effect=lambda **kw:
                   actual_client(transport=httpx.MockTransport(handler), **kw)):
            self.assertEqual([chunk async for chunk in provider.stream([])], ["你好"])
        self.assertNotIn("test-secret", str(provider.public()))

    async def test_truncated_stream_and_upstream_error(self):
        provider = Provider({"AI_BASE_URL": "https://example.test/v1", "AI_MODEL": "test"})
        actual_client = httpx.AsyncClient
        for response in (httpx.Response(401, text="SECRET"), httpx.Response(200,
                         headers={"Content-Type": "text/event-stream"}, text=(
                             'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'))):
            with patch("lunar_api.loop.ai.provider.httpx.AsyncClient", side_effect=lambda **kw:
                       actual_client(transport=httpx.MockTransport(lambda req: response), **kw)):
                with self.assertRaises(ServiceError) as context:
                    _ = [chunk async for chunk in provider.stream([])]
                self.assertNotIn("SECRET", context.exception.message)

    async def test_agent_calls_provider_directly(self):
        class FakeProvider:
            model = "test"

            def public(self):
                return {"configured": True, "model": self.model}

            async def stream(self, messages):
                yield "hello"

            async def complete(self, messages):
                return json.dumps(LESSON, ensure_ascii=False)

        agent = Agent(FakeProvider())
        self.assertTrue(agent.public()["configured"])
        result = [item async for item in agent.generate([])]
        self.assertEqual(result[-1], ("done", {"text": "hello", "model": "test"}))
        self.assertEqual(await agent.reflect("task", "answer", "feedback"), LESSON)
        async def judge_result(messages):
            self.assertIn('"answerA": "new"', messages[-1]["content"])
            return json.dumps({"scoreA": 9, "scoreB": 3, "constraintsA": True,
                               "constraintsB": True, "reason": "满足反馈。"})
        agent.provider.complete = judge_result
        with patch("lunar_api.loop.ai.agent.secrets.randbelow", return_value=0):
            self.assertTrue((await agent.judge("task", "feedback", "old", "new"))["passed"])

    async def test_sse_multiline(self):
        async def lines():
            for line in ["event: delta", 'data: {"text":', 'data: "你好"}', ""]:
                yield line
        events = [item async for item in iter_events(lines())]
        self.assertEqual(json.loads(events[0][1]), {"text": "你好"})


if __name__ == "__main__":
    unittest.main()
