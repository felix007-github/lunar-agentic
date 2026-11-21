import asyncio
import copy
import shutil
import unittest
from pathlib import Path
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.memory.governance import status
from lunar_api.loop.storage.store import Store
from tests.loop.test_services import FakeAI, decode_events


class MatterAI(FakeAI):
    def __init__(self):
        super().__init__()
        self.assessed = []
        self.invalid_scope = False

    async def observe(self, messages):
        text = messages[-1]["content"]
        if text == "以后解释概念用三个要点。":
            return {"title": "个人格式偏好", "lesson": "解释概念时用三个要点。", "rationale": "用户明确要求。",
                    "type": "preference", "scope": "global", "tags": ["解释"], "key": "response.format",
                    "conditions": ["解释"], "evidenceQuote": text, "evidenceKind": "explicit", "confidence": .99}
        return {"skip": True, "reason": "没有新记忆信号"}

    async def observe_matter(self, messages):
        text = messages[-1]["content"]
        if text.startswith(("本案", "更正本案", "对方主张")):
            return {"title": "交付日期", "lesson": "模型改写不作为事实原文。", "rationale": "用户提供本案背景。",
                    "type": "fact", "scope": "global" if self.invalid_scope else "matter", "tags": ["交付"],
                    "key": "fact.contract.delivery_date", "conditions": ["交付"], "matterId": "demo-b",
                    "evidenceQuote": text[-8:], "evidenceKind": "explicit", "confidence": .99}
        return await self.observe(messages)

    async def assess_memories(self, query, memories):
        self.assessed.extend(copy.deepcopy(memories))
        return {m["id"]: {"applicable": True, "reason": "受控测试判断"} for m in memories}


class MatterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.store, self.ai = Store(self.directory), MatterAI()
        self.app = create_app(self.store, self.ai)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:4319",
                                       headers={"Origin": "http://127.0.0.1:5100"})

    async def asyncTearDown(self):
        worker = getattr(self.app.state.loop, "memory_worker", None)
        if worker and not worker.done():
            worker.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await worker
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    async def new(self, matter=None):
        response = await self.client.post("/api/rsi/conversations", json={"matterId": matter})
        self.assertEqual(response.status_code, 200)
        return response.json()["conversation"]["id"]

    async def send(self, chat, text, **options):
        response = await self.client.post("/api/rsi/chat", json={"conversationId": chat, "message": text, **options})
        self.assertEqual(response.status_code, 200)
        events = decode_events(response)
        self.assertEqual(events[-1][0], "done")
        worker = getattr(self.app.state.loop, "memory_worker", None)
        if worker:
            await asyncio.wait_for(worker, 2)
        return next(c for c in self.store.state["conversations"] if c["id"] == chat)["messages"][-1]

    async def test_same_matter_new_conversation_reuses_user_statement_and_persists(self):
        a = await self.new("demo-a")
        statement = "本案交付日期为2026年8月1日。"
        await self.send(a, statement)
        memory = self.store.state["memories"][0]
        self.assertEqual(memory["matterId"], "demo-a")  # Model's forged demo-b is ignored.
        self.assertEqual(memory["lesson"], statement)
        self.assertEqual(memory["assertionStatus"], "user_reported")
        self.assertEqual(memory["conditions"], ["*"])
        second = await self.new("demo-a")
        answer = await self.send(second, "请概括本案背景。")
        self.assertEqual(answer["memoryIds"], [memory["id"]])
        self.assertIn(statement, str(answer["trace"]["messages"]))
        self.assertIn("未经核验", str(answer["trace"]["messages"]))
        self.assertEqual(answer["trace"]["memoryPolicy"]["matterId"], "demo-a")
        self.assertEqual(Store(self.directory).state, self.store.state)

    async def test_other_matter_cannot_read_statement_or_send_it_to_relevance_model(self):
        a = await self.new("demo-a")
        statement = "本案交付日期为2026年8月1日。"
        await self.send(a, statement)
        b = await self.new("demo-b")
        answer = await self.send(b, "本案交付日期是什么？")
        self.assertEqual(answer["memoryIds"], [])
        self.assertEqual(answer["trace"]["memoryPolicy"]["memoryStates"], [])
        self.assertNotIn(statement, str(answer["trace"]["messages"]))
        self.assertEqual(self.ai.assessed, [])
        self.assertEqual(answer["trace"]["memoryDecisions"][0]["reason"], "不属于当前案件")
        self.assertEqual(answer["trace"]["memoryDecisions"][0]["title"], "其他案件记忆")

    async def test_same_key_in_different_matters_does_not_replace_and_rollback_is_local(self):
        a, b = await self.new("demo-a"), await self.new("demo-b")
        await self.send(a, "本案交付日期为2026年8月1日。")
        await self.send(b, "本案交付日期为2026年9月9日。")
        old, other = self.store.state["memories"]
        self.assertEqual(status(old), "active")
        self.assertEqual(status(other), "active")
        await self.send(a, "更正本案交付日期为2026年8月3日。")
        latest = self.store.state["memories"][-1]
        self.assertEqual(old["replacedBy"], latest["id"])
        self.assertEqual(status(other), "active")
        state = (await self.client.get("/api/rsi/state")).json()
        proposal = next(p for p in state["proposals"] if p.get("memoryId") == latest["id"])
        response = await self.client.post(f"/api/rsi/proposals/{proposal['id']}/rollback", json={
                    "expectedVersion": state["version"], "restoreIds": [old["id"]]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(status(old), "active")
        self.assertEqual(status(other), "active")

    async def test_personal_preference_is_shared_but_case_facts_are_not(self):
        a, b = await self.new("demo-a"), await self.new("demo-b")
        await self.send(a, "以后解释概念用三个要点。")
        preference = self.store.state["memories"][0]
        await self.send(a, "本案交付日期为2026年8月1日。")
        answer = await self.send(b, "解释本案问题。")
        self.assertEqual(answer["memoryIds"], [preference["id"]])
        self.assertNotIn("2026年8月1日", str(answer["trace"]["messages"]))
        self.assertTrue(all(m["type"] == "preference" for m in self.ai.assessed))

    async def test_same_matter_is_not_tied_to_source_conversation_survival(self):
        a = await self.new("demo-a")
        await self.send(a, "本案交付日期为2026年8月1日。")
        second = await self.new("demo-a")
        await self.client.delete(f"/api/rsi/conversations/{a}")
        answer = await self.send(second, "本案背景是什么？")
        self.assertEqual(len(answer["memoryIds"]), 1)
        self.assertTrue(self.store.state["memories"][0]["evidence"]["sourceDeleted"])

    async def test_case_binding_cannot_be_changed_by_chat_request(self):
        a = await self.new("demo-a")
        response = await self.client.post("/api/rsi/chat", json={"conversationId": a, "matterId": "demo-b", "message": "测试"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual((await self.client.post("/api/rsi/conversations", json={"matterId": "unknown"})).status_code, 400)
        self.assertEqual(self.ai.calls, [])

    async def test_fact_cannot_be_promoted_to_global_memory(self):
        a = await self.new("demo-a")
        self.ai.invalid_scope = True
        answer = await self.send(a, "本案交付日期为2026年8月1日。")
        self.assertEqual(answer["autoMemory"]["status"], "failed")
        self.assertEqual(self.store.state["memories"], [])

    async def test_full_user_attribution_is_preserved_not_model_rewrite(self):
        a = await self.new("demo-a")
        text = "对方主张本案交付日期是2026年8月1日，我方尚未确认。"
        await self.send(a, text)
        memory = self.store.state["memories"][0]
        self.assertEqual(memory["lesson"], text)
        self.assertEqual(memory["evidence"]["quote"], text)
        self.assertEqual(memory["evidence"]["assertionStatus"], "user_reported")

    async def test_general_chat_never_receives_matter_fact_even_if_source_id_matches(self):
        a = await self.new("demo-a")
        await self.send(a, "本案交付日期为2026年8月1日。")
        general = await self.new()
        self.store.state["memories"][0]["conversationId"] = general
        answer = await self.send(general, "解释本案背景。")
        self.assertEqual(answer["memoryIds"], [])
        self.assertNotIn("2026年8月1日", str(answer["trace"]["messages"]))

    async def test_memory_off_does_not_expose_other_matter_titles_in_trace(self):
        a, b = await self.new("demo-a"), await self.new("demo-b")
        await self.send(a, "本案交付日期为2026年8月1日。")
        answer = await self.send(b, "本案背景是什么？", useMemory=False)
        self.assertEqual(answer["trace"]["memoryDecisions"], [])
        self.assertNotIn("2026年8月1日", str(answer["trace"]["messages"]))

    async def test_ignoring_preferences_keeps_case_background_available(self):
        a = await self.new("demo-a")
        await self.send(a, "以后解释概念用三个要点。")
        await self.send(a, "本案交付日期为2026年8月1日。")
        fact = self.store.state["memories"][-1]
        answer = await self.send(await self.new("demo-a"), "解释本案背景。", ignorePreferences=True)
        self.assertEqual(answer["memoryIds"], [fact["id"]])
        self.assertEqual(answer["trace"]["memories"][0]["matterId"], "demo-a")
        self.assertEqual(answer["trace"]["memories"][0]["assertionStatus"], "user_reported")
