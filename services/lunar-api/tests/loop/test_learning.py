import asyncio
import shutil
import unittest
from pathlib import Path
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.memory.learning import consolidate
from lunar_api.loop.storage.store import Store, conversation
from tests.loop.test_services import FakeAI, LESSON, decode_events


def observation(**changes):
    return {**LESSON, "key": "response.format", "conditions": ["技术概念", "解释"], "ttlDays": 30,
            "evidenceKind": "explicit", "evidenceQuote": "以后解释技术概念先给结论", "confidence": .95, **changes}


class AutomaticLearningTests(unittest.TestCase):
    def setUp(self):
        self.chat = conversation()
        self.state = {"conversations": [self.chat], "memories": [], "proposals": [], "version": 0}
        self.user = {"id": "user", "content": "以后解释技术概念先给结论"}
        self.answer = {"id": "answer"}

    def apply(self, value):
        return consolidate(self.state, self.chat, self.user, self.answer, value)

    def test_explicit_preference_automatically_activates_with_evidence(self):
        result = self.apply(observation())
        self.assertEqual(result["outcome"], "created")
        memory = self.state["memories"][0]
        self.assertTrue(memory["active"])
        self.assertEqual(memory["evidence"]["messageId"], "user")
        self.assertEqual(self.state["proposals"][0]["activated"], True)

    def test_skip_does_not_invent_memory(self):
        self.assertEqual(self.apply({"skip": True})["status"], "skipped")
        self.assertEqual(self.state["memories"], [])

    def test_duplicate_reinforces_without_new_memory(self):
        self.apply(observation())
        self.user["id"] = "second"
        self.assertEqual(self.apply(observation())["outcome"], "reinforced")
        self.assertEqual(len(self.state["memories"]), 1)

    def test_new_explicit_preference_replaces_old_and_records_route(self):
        self.apply(observation())
        self.user.update(id="second", content="以后解释技术概念详细展开")
        result = self.apply(observation(lesson="解释技术概念时详细展开。", evidenceQuote="以后解释技术概念详细展开"))
        self.assertEqual(result["outcome"], "replaced")
        old, new = self.state["memories"]
        self.assertFalse(old["active"])
        self.assertEqual(old["replacedBy"], new["id"])

    def test_disabled_rule_is_not_automatically_revived(self):
        self.apply(observation())
        self.state["memories"][0]["active"] = False
        self.assertEqual(self.apply(observation())["outcome"], "blocked")
        self.assertEqual(len(self.state["memories"]), 1)

    def test_new_explicit_request_can_replace_disabled_rule(self):
        self.apply(observation())
        old = self.state["memories"][0]
        old.update(active=False, disabledAtVersion=2)
        self.state["version"] = 2
        self.user["id"] = "new-user-message"
        self.answer["trace"] = {"version": 2}
        result = self.apply(observation())
        self.assertEqual(result["outcome"], "replaced")
        new = self.state["memories"][-1]
        self.assertTrue(new["active"])
        self.assertFalse(old["active"])
        self.assertEqual(old["replacedBy"], new["id"])

    def test_inference_and_pre_disable_jobs_cannot_restore_disabled_rule(self):
        self.apply(observation())
        old = self.state["memories"][0]
        old.update(active=False, disabledAtVersion=2)
        self.user["id"] = "other-message"
        self.answer["trace"] = {"version": 1}
        self.assertEqual(self.apply(observation())["outcome"], "blocked")
        self.answer["trace"] = {"version": 2}
        self.assertEqual(self.apply(observation(evidenceKind="inferred"))["outcome"], "blocked")
        self.assertEqual(len(self.state["memories"]), 1)

    def test_legacy_disabled_record_accepts_only_post_disable_user_message(self):
        self.apply(observation())
        old = self.state["memories"][0]
        old["active"] = False
        old["events"].append({"action": "disabled", "at": "2026-11-06T07:00:00Z"})
        self.user.update(id="fresh", createdAt="2026-11-06T06:59:59Z")
        self.assertEqual(self.apply(observation())["outcome"], "blocked")
        self.user["createdAt"] = "2026-11-06T07:00:01Z"
        self.assertEqual(self.apply(observation())["outcome"], "replaced")

    def test_automatic_ttl_is_server_default_not_model_choice(self):
        self.apply(observation(ttlDays=365))
        self.assertEqual(self.state["memories"][0]["ttlDays"], 30)
        self.assertEqual(self.state["proposals"][0]["lesson"]["ttlDays"], 30)

    def test_inference_requires_distinct_support_and_does_not_override(self):
        value = observation(evidenceKind="inferred")
        for identifier in ("one", "one", "two"):
            self.user["id"] = identifier
            self.assertEqual(self.apply(value)["outcome"], "observing")
        self.user["id"] = "three"
        self.assertEqual(self.apply(value)["outcome"], "created")
        self.user["content"] = "以后解释技术概念先给结论"
        for identifier in ("four", "five", "six"):
            self.user["id"] = identifier
            self.assertEqual(self.apply({**value, "lesson": "另一种不同策略"})["outcome"], "observing")
        self.assertEqual(len(self.state["memories"]), 1)

    def test_invalid_quote_and_low_confidence_do_not_activate(self):
        from lunar_api.loop.core.protocol import ServiceError
        with self.assertRaises(ServiceError):
            self.apply(observation(evidenceQuote="伪造原文"))
        self.assertEqual(self.apply(observation(confidence=.5))["outcome"], "observing")
        self.assertEqual(self.state["memories"], [])


class AutomaticAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.store = Store(self.directory)
        self.ai = FakeAI()
        self.entered, self.release = asyncio.Event(), asyncio.Event()

        async def observe(messages):
            self.entered.set()
            await self.release.wait()
            return observation()
        self.ai.observe = observe
        self.app = create_app(self.store, self.ai)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                       base_url="http://127.0.0.1:4319", headers={"Origin": "http://127.0.0.1:5100"})
        self.chat_id = self.store.state["conversations"][0]["id"]

    async def asyncTearDown(self):
        self.release.set()
        worker = getattr(self.app.state.loop, "memory_worker", None)
        if worker:
            await asyncio.wait_for(worker, 2)
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    async def send(self):
        response = await self.client.post("/api/rsi/chat", json={"conversationId": self.chat_id,
                                         "message": "以后解释技术概念先给结论"})
        answer = decode_events(response)[-1][1]["assistant"]
        self.assertEqual(answer["status"], "complete")
        await asyncio.wait_for(self.entered.wait(), 2)
        return answer

    async def test_normal_chat_returns_before_learning_and_persists_automatic_memory(self):
        answer = await self.send()
        self.assertFalse(self.store.lock.locked())
        self.assertEqual(self.store.state["memories"], [])
        self.release.set()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        stored = Store(self.directory).state
        self.assertTrue(stored["memories"][0]["active"])
        self.assertEqual(stored["conversations"][0]["messages"][-1]["autoMemory"]["status"], "done")
        self.assertEqual(stored["memories"][0]["evidence"]["answerId"], answer["id"])

    async def test_normal_chat_after_disable_accepts_new_explicit_preference(self):
        await self.send()
        self.release.set()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        old_id = self.store.state["memories"][0]["id"]
        await self.client.post(f"/api/rsi/memories/{old_id}", json={"active": False})
        await self.send()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        old, current = self.store.state["memories"]
        self.assertFalse(old["active"])
        self.assertEqual(old["replacedBy"], current["id"])
        self.assertTrue(current["active"])

    async def test_deleting_source_during_analysis_does_not_resurrect_it(self):
        await self.send()
        await self.client.delete(f"/api/rsi/conversations/{self.chat_id}")
        self.release.set()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        self.assertEqual(self.store.state["memories"], [])
        self.assertEqual(self.store.state["proposals"], [])

    async def test_background_failure_does_not_fail_answer(self):
        async def broken(messages):
            raise RuntimeError("synthetic failure")
        self.ai.observe = broken
        response = await self.client.post("/api/rsi/chat", json={"conversationId": self.chat_id, "message": "你好"})
        self.assertEqual(decode_events(response)[-1][1]["assistant"]["status"], "complete")
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        self.assertEqual(self.store.state["conversations"][0]["messages"][-1]["autoMemory"]["status"], "failed")

    async def test_user_memory_change_discards_stale_background_result(self):
        await self.send()
        self.store.state["version"] += 1
        self.release.set()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        self.assertEqual(self.store.state["memories"], [])
        self.assertEqual(self.store.state["conversations"][0]["messages"][-1]["autoMemory"]["status"], "skipped")

    async def test_reset_clears_both_collections_and_blocks_inflight_learning(self):
        await self.send()
        self.store.state["proposals"].append({"id": "old"})
        result = await self.client.post("/api/rsi/governance/reset")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["memories"], [])
        self.assertEqual(result.json()["proposals"], [])
        self.release.set()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        stored = Store(self.directory).state
        self.assertEqual(stored["memories"], [])
        self.assertEqual(stored["proposals"], [])
        self.assertEqual(len(stored["conversations"][0]["messages"]), 2)

    async def test_full_reset_leaves_only_empty_chat_and_blocks_old_job(self):
        await self.send()
        result = await self.client.post("/api/rsi/reset")
        self.assertEqual(result.status_code, 200)
        self.release.set()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        stored = Store(self.directory).state
        self.assertEqual(stored["memories"], [])
        self.assertEqual(stored["proposals"], [])
        self.assertEqual(len(stored["conversations"]), 1)
        self.assertEqual(stored["conversations"][0]["messages"], [])
        self.assertNotEqual(stored["conversations"][0]["id"], self.chat_id)

    async def test_restart_resumes_pending_job(self):
        self.store.state["conversations"][0]["messages"] = [
            {"id": "u", "role": "user", "content": "以后解释技术概念先给结论", "status": "complete"},
            {"id": "a", "role": "assistant", "content": "好的", "status": "complete", "autoMemory": {"status": "processing"}}]
        self.store.save()
        self.release.set()
        restarted = create_app(Store(self.directory), self.ai)
        async with restarted.router.lifespan_context(restarted):
            await asyncio.wait_for(restarted.state.loop.memory_worker, 2)
        self.assertEqual(len(Store(self.directory).state["memories"]), 1)
        async with restarted.router.lifespan_context(restarted):
            await asyncio.wait_for(restarted.state.loop.memory_worker, 2)
        self.assertEqual(len(Store(self.directory).state["proposals"]), 1)
