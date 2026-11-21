import shutil
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.memory.governance import admission, initialize, policy, select, status, timestamp
from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.storage.store import Store
from tests.loop.test_services import FakeAI, LESSON, decode_events


def approved(identifier="m", **changes):
    memory = {**LESSON, "id": identifier, "active": True, "conversationId": "chat",
              "createdAt": "2026-11-05T00:00:00Z", **changes}
    initialize(memory, policy(memory, {"key": "response.length", "conditions": ["解释"], "ttlDays": 30}))
    return memory


class GovernanceTests(unittest.TestCase):
    def test_only_reviewed_unexpired_active_memories_are_recalled(self):
        good = approved()
        expired = approved("old")
        expired["expiresAt"] = "2000-01-01T00:00:00Z"
        disabled = approved("off", active=False)
        legacy = {**LESSON, "id": "legacy", "active": True}
        found, decisions = select([good, expired, disabled, legacy], "解释 RAG", "chat")
        self.assertEqual([m["id"] for m in found], ["m"])
        self.assertEqual([d["reason"] for d in decisions[1:]], ["已过期", "已停用", "缺少治理信息，待人工复核"])

    def test_context_is_required_and_explicit_override_blocks_preferences(self):
        memory = approved()
        self.assertEqual(select([memory], "今晚吃什么", "chat")[0], [])
        self.assertEqual(select([memory], "解释 RAG", "chat", True)[0], [])
        self.assertEqual(select([memory], "解释 RAG", "chat", True)[1][0]["reason"], "用户要求本轮忽略偏好")

    def test_specific_scope_wins_and_each_rule_is_injected_once(self):
        global_rule = approved("global")
        local_rule = approved("local", scope="conversation")
        other_chat = approved("private", scope="conversation", conversationId="other")
        found, _ = select([global_rule, local_rule, other_chat], "解释 RAG", "chat")
        self.assertEqual([m["id"] for m in found], ["local"])

    def test_duplicate_conflict_and_separate_conditions(self):
        old = approved()
        rule = policy(LESSON, {"key": "response.length", "conditions": ["解释"]})
        duplicate, conflicts = admission([old], LESSON, rule, "chat")
        self.assertEqual(duplicate["id"], "m")
        self.assertEqual(conflicts, [])
        changed = {**LESSON, "lesson": "默认详细解释。"}
        self.assertEqual(admission([old], changed, rule, "chat")[1][0]["id"], "m")
        self.assertEqual(admission([old], changed, {**rule, "conditions": ["写作"]}, "chat"), (None, []))

    def test_invalid_policy_and_credentials_are_rejected(self):
        for supplied in ({"ttlDays": 0}, {"ttlDays": 366}, {"conditions": []},
                         {"conditions": ["*", "解释"]}, {"key": "invalid key"}):
            with self.assertRaises(ServiceError):
                policy(LESSON, supplied)
        with self.assertRaises(ServiceError):
            policy({**LESSON, "lesson": "sk-abcdefghijklmnopqrstuv"}, {})

    def test_expiration_boundary_is_deterministic(self):
        memory = approved()
        boundary = datetime.fromisoformat(memory["expiresAt"].replace("Z", "+00:00"))
        self.assertEqual(status(memory, boundary), "expired")
        self.assertEqual(status(memory, boundary - timedelta(seconds=1)), "active")


class GovernanceAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)
        self.store, self.ai = Store(self.directory), FakeAI()
        self.chat_id = self.store.state["conversations"][0]["id"]
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.store, self.ai)),
                                       base_url="http://127.0.0.1:4319", headers={"Origin": "http://127.0.0.1:5100"})

    async def asyncTearDown(self):
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    def proposal(self, text=None):
        item = {"id": str(uuid4()), "conversationId": self.chat_id, "activated": False,
                "judgment": {"passed": True}, "lesson": {**LESSON, "key": "response.length",
                "conditions": ["解释"], "ttlDays": 30}}
        if text:
            item["lesson"]["lesson"] = text
        self.store.state["proposals"].append(item)
        return item

    async def test_replacement_requires_exact_confirmed_conflict_and_cannot_revive_old(self):
        first = self.proposal()
        result = await self.client.post("/api/rsi/activate", json={"proposalId": first["id"]})
        old = result.json()["memories"][0]
        second = self.proposal("默认详细解释，并提供例子。")
        preview = (await self.client.post("/api/rsi/governance/preview", json={"proposalId": second["id"]})).json()
        self.assertEqual(preview["conflicts"][0]["id"], old["id"])
        self.assertEqual((await self.client.post("/api/rsi/activate", json={"proposalId": second["id"]})).status_code, 409)
        payload = {"proposalId": second["id"], "confirmConflictIds": [old["id"]]}
        result = (await self.client.post("/api/rsi/activate", json=payload)).json()
        self.assertEqual(result["memories"][0]["governanceStatus"], "superseded")
        self.assertEqual(result["memories"][1]["governanceStatus"], "active")
        self.assertEqual((await self.client.post(f"/api/rsi/memories/{old['id']}", json={"active": True})).status_code, 409)
        found = select(Store(self.directory).state["memories"], "解释 Agent", self.chat_id)[0]
        self.assertEqual(len(found), 1)
        self.assertIn("详细", found[0]["lesson"])

    async def test_duplicate_reuses_existing_memory(self):
        first, second = self.proposal(), self.proposal()
        await self.client.post("/api/rsi/activate", json={"proposalId": first["id"]})
        result = (await self.client.post("/api/rsi/activate", json={"proposalId": second["id"]})).json()
        self.assertEqual(len(result["memories"]), 1)
        self.assertEqual(first["memoryId"], second["memoryId"])
        self.assertEqual(result["memories"][0]["events"][-1]["action"], "duplicate_confirmed")

    async def test_usage_is_traced_override_blocks_it_and_revocation_takes_effect(self):
        proposal = self.proposal()
        result = (await self.client.post("/api/rsi/activate", json={"proposalId": proposal["id"]})).json()
        identifier = result["memories"][0]["id"]
        payload = {"conversationId": self.chat_id, "message": "解释 RAG"}
        result = decode_events(await self.client.post("/api/rsi/chat", json=payload))[-1][1]["assistant"]
        self.assertEqual(result["memoryIds"], [identifier])
        self.assertTrue(result["trace"]["memoryDecisions"][0]["used"])
        self.assertEqual(self.store.state["memories"][0]["useCount"], 1)
        result = decode_events(await self.client.post("/api/rsi/chat", json={**payload, "ignorePreferences": True}))[-1][1]["assistant"]
        self.assertEqual(result["memoryIds"], [])
        await self.client.post(f"/api/rsi/memories/{identifier}", json={"active": False})
        result = decode_events(await self.client.post("/api/rsi/chat", json=payload))[-1][1]["assistant"]
        self.assertEqual(result["memoryIds"], [])

    async def test_legacy_requires_review_and_expired_memory_requires_renewal(self):
        legacy = {**LESSON, "id": "legacy", "active": True, "conversationId": self.chat_id,
                  "createdAt": timestamp(datetime.now(timezone.utc))}
        self.store.state["memories"].append(legacy)
        self.assertEqual((await self.client.get("/api/rsi/state")).json()["memories"][0]["governanceStatus"], "unreviewed")
        result = await self.client.post("/api/rsi/memories/legacy", json={"active": True, "key": "response.length", "conditions": ["解释"], "ttlDays": 7})
        self.assertEqual(result.json()["memories"][0]["governanceStatus"], "active")
        legacy["expiresAt"] = "2000-01-01T00:00:00Z"
        self.assertEqual(status(legacy), "expired")
        result = await self.client.post("/api/rsi/memories/legacy", json={"active": True})
        self.assertEqual(result.json()["memories"][0]["governanceStatus"], "active")

    async def test_edit_active_applicability_enables_cross_conversation_recall(self):
        proposal = self.proposal()
        result = (await self.client.post("/api/rsi/activate", json={"proposalId": proposal["id"]})).json()
        identifier = result["memories"][0]["id"]
        next_chat = (await self.client.post("/api/rsi/conversations")).json()["conversation"]["id"]
        payload = {"conversationId": next_chat, "message": "什么是向量数据库？"}
        before = decode_events(await self.client.post("/api/rsi/chat", json=payload))[-1][1]["assistant"]
        self.assertEqual(before["memoryIds"], [])
        self.assertEqual(before["trace"]["memoryDecisions"][0]["reason"], "不满足适用词条件")
        response = await self.client.post(f"/api/rsi/memories/{identifier}", json={
            "active": True, "key": "response.length", "conditions": ["*"], "ttlDays": 30})
        self.assertEqual(response.status_code, 200)
        after = decode_events(await self.client.post("/api/rsi/chat", json=payload))[-1][1]["assistant"]
        self.assertEqual(after["memoryIds"], [identifier])
        self.assertIn(LESSON["lesson"], str(after["trace"]["messages"]))

    async def test_semantic_recall_is_injected_across_conversations(self):
        from tests.loop.test_recall import SemanticAI
        self.ai.assess_memories = SemanticAI().assess_memories
        proposal = self.proposal()
        result = (await self.client.post("/api/rsi/activate", json={"proposalId": proposal["id"]})).json()
        identifier = result["memories"][0]["id"]
        next_chat = (await self.client.post("/api/rsi/conversations")).json()["conversation"]["id"]
        payload = {"conversationId": next_chat, "message": "什么是向量数据库？"}
        result = decode_events(await self.client.post("/api/rsi/chat", json=payload))[-1][1]["assistant"]
        self.assertEqual(result["memoryIds"], [identifier])
        self.assertEqual(result["trace"]["recall"]["mode"], "semantic")
        self.assertIn(LESSON["lesson"], str(result["trace"]["messages"]))
        self.assertEqual(self.store.state["memories"][0]["useCount"], 1)
        result = decode_events(await self.client.post("/api/rsi/chat", json={**payload, "useMemory": False}))[-1][1]["assistant"]
        self.assertEqual(result["trace"]["recall"]["mode"], "off")
        self.assertEqual(result["memoryIds"], [])

    async def test_existing_chats_receive_live_disabled_and_deleted_policy(self):
        proposal = self.proposal("解释概念时使用两段自然段。")
        memory = (await self.client.post("/api/rsi/activate", json={"proposalId": proposal["id"]})).json()["memories"][0]
        other = (await self.client.post("/api/rsi/conversations")).json()["conversation"]["id"]
        payload = {"conversationId": self.chat_id, "message": "以后解释概念用两段自然段。"}
        first = decode_events(await self.client.post("/api/rsi/chat", json=payload))[-1][1]["assistant"]
        first_version = first["trace"]["memoryPolicy"]["version"]
        await self.client.post("/api/rsi/chat", json={**payload, "conversationId": other})
        await self.client.post(f"/api/rsi/memories/{memory['id']}", json={"active": False})
        for chat_id in (self.chat_id, other):
            answer = decode_events(await self.client.post("/api/rsi/chat", json={"conversationId": chat_id, "message": "解释向量索引"}))[-1][1]["assistant"]
            live = answer["trace"]["memoryPolicy"]
            self.assertGreater(live["version"], first_version)
            self.assertEqual(live["effectiveMemories"], [])
            self.assertEqual(live["memoryStates"][0]["status"], "disabled")
            messages = answer["trace"]["messages"]
            self.assertIn("以后解释概念用两段自然段。", str(messages[:-2]))
            self.assertEqual(messages[-2]["role"], "system")
            self.assertIn("不能重新激活已停用", messages[-2]["content"])
            self.assertEqual(messages[-1]["content"], "解释向量索引")
        await self.client.delete(f"/api/rsi/memories/{memory['id']}")
        answer = decode_events(await self.client.post("/api/rsi/chat", json={"conversationId": self.chat_id, "message": "解释 RAG"}))[-1][1]["assistant"]
        self.assertEqual(answer["trace"]["memoryPolicy"]["memoryStates"], [])
        self.assertEqual(answer["trace"]["memoryPolicy"]["effectiveMemories"], [])

    async def test_existing_chat_receives_replacement_instead_of_historical_setting(self):
        first = self.proposal("默认三点式解释。")
        memory = (await self.client.post("/api/rsi/activate", json={"proposalId": first["id"]})).json()["memories"][0]
        await self.client.post("/api/rsi/chat", json={"conversationId": self.chat_id, "message": "以后用三点式解释。"})
        second = self.proposal("默认两段自然段解释。")
        await self.client.post("/api/rsi/activate", json={"proposalId": second["id"], "confirmConflictIds": [memory["id"]]})
        answer = decode_events(await self.client.post("/api/rsi/chat", json={"conversationId": self.chat_id, "message": "解释 RAG"}))[-1][1]["assistant"]
        live = answer["trace"]["memoryPolicy"]
        self.assertEqual([m["lesson"] for m in live["effectiveMemories"]], ["默认两段自然段解释。"])
        self.assertEqual(live["memoryStates"][0]["status"], "superseded")

    async def test_reflection_can_decline_to_create_memory(self):
        result = decode_events(await self.client.post("/api/rsi/chat", json={"conversationId": self.chat_id, "message": "你好"}))[-1][1]
        async def skip(*args):
            return {"skip": True, "reason": "一次性请求"}
        self.ai.reflect = skip
        result = decode_events(await self.client.post("/api/rsi/learn", json={"conversationId": self.chat_id,
                              "messageId": result["assistant"]["id"], "feedback": "仅这一次简短回答"}))[-1][1]
        self.assertTrue(result["skipped"])
        self.assertEqual(self.store.state["proposals"], [])
