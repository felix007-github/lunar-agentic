import asyncio
import copy
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.memory.governance import select, status
from lunar_api.loop.memory.learning import consolidate
from lunar_api.loop.storage.store import Store, now
from tests.loop.test_services import FakeAI, LESSON, decode_events


class RollbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.store, self.ai = Store(self.directory), FakeAI()
        self.chat_id = self.store.state["conversations"][0]["id"]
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

    async def activate(self, text, conditions=None):
        proposal = {"id": str(uuid4()), "conversationId": self.chat_id, "activated": False,
                    "judgment": {"passed": True}, "lesson": {**LESSON, "lesson": text,
                    "key": "response.format", "conditions": conditions or ["解释"], "ttlDays": 30}}
        self.store.state["proposals"].append(proposal)
        preview = (await self.client.post("/api/rsi/governance/preview", json={"proposalId": proposal["id"]})).json()
        response = await self.client.post("/api/rsi/activate", json={"proposalId": proposal["id"],
                    "confirmConflictIds": sorted(m["id"] for m in preview["conflicts"])})
        self.assertEqual(response.status_code, 200)
        memory = next(m for m in self.store.state["memories"] if m["id"] == proposal["memoryId"])
        return proposal, memory

    async def undo(self, proposal, **changes):
        state = (await self.client.get("/api/rsi/state")).json()
        item = next(p for p in state["proposals"] if p["id"] == proposal["id"])
        payload = {"expectedVersion": state["version"], "restoreIds": sorted(m["id"] for m in item["rollbackInfo"].get("restored", []))}
        return await self.client.post(f"/api/rsi/proposals/{proposal['id']}/rollback", json={**payload, **changes})

    async def test_undo_restores_previous_without_renewing_and_updates_other_chat(self):
        _, old = await self.activate("默认三个要点解释。")
        expiry = old["expiresAt"]
        proposal, current = await self.activate("默认两段自然段解释。")
        response = await self.undo(proposal)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["rollback"]["restoredIds"], [old["id"]])
        self.assertEqual(status(old), "active")
        self.assertEqual(status(current), "rolled_back")
        self.assertEqual(old["expiresAt"], expiry)
        self.assertTrue(proposal["rolledBackAt"])
        self.assertEqual([m["id"] for m in select(self.store.state["memories"], "解释 RAG", "another-chat")[0]], [old["id"]])
        chat = (await self.client.post("/api/rsi/conversations")).json()["conversation"]["id"]
        answer = decode_events(await self.client.post("/api/rsi/chat", json={"conversationId": chat, "message": "解释 RAG"}))[-1][1]["assistant"]
        self.assertEqual(answer["memoryIds"], [old["id"]])
        self.assertIn(old["lesson"], str(answer["trace"]["memoryPolicy"]["effectiveMemories"]))
        persisted = Store(self.directory).state
        self.assertEqual(persisted, self.store.state)

    async def test_expired_previous_is_not_renewed_or_enabled(self):
        _, old = await self.activate("原规则")
        proposal, current = await self.activate("新规则")
        old["expiresAt"] = "2000-01-01T00:00:00Z"
        response = await self.undo(proposal)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["rollback"]["restoredIds"], [])
        self.assertIn("已过期", response.json()["rollback"]["skipped"][0]["reason"])
        self.assertFalse(old["active"])
        self.assertEqual(status(current), "rolled_back")

    async def test_deleted_previous_is_not_reconstructed(self):
        _, old = await self.activate("原规则")
        proposal, current = await self.activate("新规则")
        await self.client.delete(f"/api/rsi/memories/{old['id']}")
        response = await self.undo(proposal)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["rollback"]["restoredIds"], [])
        self.assertEqual(len(self.store.state["memories"]), 1)

    async def test_previously_disabled_memory_stays_disabled(self):
        _, old = await self.activate("原规则")
        await self.client.post(f"/api/rsi/memories/{old['id']}", json={"active": False})
        text = "以后使用新的解释格式。"
        observation = {**LESSON, "lesson": text, "key": "response.format", "conditions": ["解释"],
                       "confidence": .99, "evidenceKind": "explicit", "evidenceQuote": text}
        consolidate(self.store.state, self.store.state["conversations"][0],
                    {"id": "fresh-user", "content": text, "createdAt": now()},
                    {"id": "answer", "trace": {"version": self.store.state["version"]}}, observation)
        proposal = self.store.state["proposals"][0]
        response = await self.undo(proposal)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["rollback"]["restoredIds"], [])
        self.assertFalse(old["active"])
        self.assertEqual(select(self.store.state["memories"], "解释", self.chat_id)[0], [])

    async def test_stale_version_restore_list_and_repeat_are_rejected(self):
        _, old = await self.activate("原规则")
        proposal, _ = await self.activate("新规则")
        before = copy.deepcopy(self.store.state)
        self.assertEqual((await self.undo(proposal, expectedVersion=-1)).status_code, 409)
        self.assertEqual((await self.undo(proposal, restoreIds=[])).status_code, 409)
        self.assertEqual(self.store.state, before)
        self.assertEqual((await self.undo(proposal)).status_code, 200)
        self.assertEqual((await self.undo(proposal)).status_code, 409)

    async def test_later_update_and_manual_edit_are_not_overwritten(self):
        await self.activate("原规则")
        second, _ = await self.activate("第二规则")
        third, current = await self.activate("第三规则")
        self.assertEqual((await self.undo(second)).status_code, 409)
        await self.client.post(f"/api/rsi/memories/{current['id']}", json={"active": True, "ttlDays": 7})
        self.assertEqual((await self.undo(third)).status_code, 409)
        self.assertEqual(current["ttlDays"], 7)

    async def test_later_parent_control_and_other_rule_conflict_are_not_overwritten(self):
        _, old = await self.activate("原规则")
        proposal, _ = await self.activate("新规则")
        await self.client.post(f"/api/rsi/memories/{old['id']}", json={"active": False})
        self.assertEqual((await self.undo(proposal)).status_code, 409)

    async def test_duplicate_confirmation_has_no_independent_memory_to_undo(self):
        await self.activate("原规则")
        repeated, _ = await self.activate("原规则")
        self.assertEqual((await self.undo(repeated)).status_code, 409)

    async def test_creation_without_previous_can_be_undone(self):
        proposal, memory = await self.activate("首次规则")
        result = await self.undo(proposal)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["rollback"]["restoredIds"], [])
        self.assertEqual(status(memory), "rolled_back")

    async def test_other_active_rule_prevents_conflicting_restore(self):
        await self.activate("原规则")
        proposal, _ = await self.activate("新规则")
        _, other = await self.activate("其他任务的生效规则", conditions=["写作"])
        self.assertEqual((await self.undo(proposal)).status_code, 409)
        self.assertEqual(status(other), "active")

    async def test_scope_change_cannot_restore_private_rule_elsewhere(self):
        _, old = await self.activate("原规则")
        proposal, _ = await self.activate("新规则")
        old.update(scope="conversation", conversationId="another-chat")
        self.assertEqual((await self.undo(proposal)).status_code, 409)

    async def test_later_duplicate_confirmation_blocks_old_undo(self):
        await self.activate("原规则")
        proposal, _ = await self.activate("新规则")
        await self.activate("新规则")
        self.assertEqual((await self.undo(proposal)).status_code, 409)

    async def test_legacy_final_events_can_recover_previous_state(self):
        _, old = await self.activate("原规则")
        proposal, current = await self.activate("新规则")
        proposal.pop("rollbackSnapshot")
        old.pop("revision")
        current.pop("revision")
        self.assertEqual((await self.undo(proposal)).status_code, 200)
        self.assertEqual(status(old), "active")

    async def test_save_failure_restores_in_memory_state(self):
        await self.activate("原规则")
        proposal, _ = await self.activate("新规则")
        before = copy.deepcopy(self.store.state)
        with patch.object(self.store, "save", side_effect=RuntimeError("synthetic save failure")):
            with self.assertRaises(RuntimeError):
                await self.undo(proposal)
        self.assertEqual(self.store.state, before)

    async def test_rolled_back_memory_cannot_be_manually_enabled_or_inferred_back(self):
        await self.activate("原规则")
        proposal, rejected = await self.activate("错误的新规则")
        await self.undo(proposal)
        self.assertEqual((await self.client.post(f"/api/rsi/memories/{rejected['id']}", json={"active": True})).status_code, 409)
        text = "观察到的表达方式"
        result = consolidate(self.store.state, self.store.state["conversations"][0],
                             {"id": "new-evidence", "content": text}, {"id": "answer"},
                             {**LESSON, "lesson": rejected["lesson"], "key": "response.format", "conditions": ["解释"],
                              "evidenceKind": "inferred", "evidenceQuote": text, "confidence": .99})
        self.assertEqual(result["outcome"], "blocked")

    async def test_pending_background_observation_cannot_undo_user_rollback(self):
        _, old = await self.activate("原规则")
        proposal, _ = await self.activate("新规则")
        entered, release = asyncio.Event(), asyncio.Event()
        async def observe(messages):
            entered.set()
            await release.wait()
            return {"skip": True, "reason": "controlled"}
        self.ai.observe = observe
        await self.client.post("/api/rsi/chat", json={"conversationId": self.chat_id, "message": "解释 RAG"})
        await asyncio.wait_for(entered.wait(), 2)
        self.assertEqual((await self.undo(proposal)).status_code, 200)
        release.set()
        await asyncio.wait_for(self.app.state.loop.memory_worker, 2)
        self.assertEqual(status(old), "active")
        self.assertEqual(self.store.state["conversations"][0]["messages"][-1]["autoMemory"]["status"], "skipped")
