import asyncio
import unittest
from unittest.mock import patch

from lunar_api.loop.memory.evidence import capture
from lunar_api.loop.memory.recall import recall
from tests.loop.test_services import memory


class SemanticAI:
    def __init__(self, applicable=True):
        self.applicable = applicable
        self.seen = []

    async def assess_memories(self, query, candidates):
        self.seen = candidates
        return {m["id"]: {"applicable": self.applicable, "reason": "当前问题属于技术概念解释"}
                for m in candidates}


class RecallTests(unittest.IsolatedAsyncioTestCase):
    async def test_paraphrase_recalls_global_memory_from_other_chat(self):
        ai = SemanticAI()
        found, decisions, info = await recall([memory("m")], "什么是向量数据库？", "new", ai)
        self.assertEqual([m["id"] for m in found], ["m"])
        self.assertTrue(decisions[0]["used"])
        self.assertEqual(info["mode"], "semantic")

    async def test_semantic_veto_even_when_keyword_matches(self):
        found, decisions, _ = await recall([memory("m")], "解释一下请假原因，写一封邮件", "new", SemanticAI(False))
        self.assertFalse(found)
        self.assertIn("语义不适用", decisions[0]["reason"])

    async def test_hard_rules_never_reach_model(self):
        ai = SemanticAI()
        memories = [memory("off", active=False), memory("expired", expiresAt="2000-01-01T00:00:00Z"),
                    memory("local", scope="conversation"), memory("ignored")]
        found, _, info = await recall(memories, "解释", "new", ai, True)
        self.assertEqual(ai.seen, [])
        self.assertEqual(found, [])
        self.assertEqual(info["candidateCount"], 0)

    async def test_timeout_and_invalid_output_fall_back(self):
        class Slow:
            async def assess_memories(self, *args):
                await asyncio.sleep(1)
        class Invalid:
            async def assess_memories(self, *args):
                return {"invented": {"applicable": True, "reason": "x"}}
        for ai in (Slow(), Invalid()):
            with patch("lunar_api.loop.memory.recall.TIMEOUT_SECONDS", .001):
                found, _, info = await recall([memory("m")], "解释 RAG", "new", ai)
            self.assertEqual(found[0]["id"], "m")
            self.assertEqual(info["mode"], "literal_fallback")

    async def test_budget_and_same_key_selection(self):
        memories = [memory(str(i)) for i in range(25)]
        ai = SemanticAI()
        found, decisions, info = await recall(memories, "什么是 RAG", "new", ai)
        self.assertEqual(len(ai.seen), 20)
        self.assertEqual(len(found), 1)
        self.assertEqual(info["candidateCount"], 20)
        self.assertEqual(sum("候选预算" in d["reason"] for d in decisions), 5)

    async def test_universal_needs_no_model(self):
        ai = SemanticAI()
        found, _, _ = await recall([memory("m", conditions=["*"])], "你好", "new", ai)
        self.assertEqual(len(found), 1)
        self.assertEqual(ai.seen, [])

    async def test_selected_reasons_belong_to_each_memory(self):
        class DifferentReasons:
            async def assess_memories(self, query, candidates):
                return {m["id"]: {"applicable": True, "reason": "原因" + m["id"]} for m in candidates}
        found, _, _ = await recall([memory("a"), memory("b", key="response.language")], "解释", "new", DifferentReasons())
        for selected in found:
            self.assertEqual(selected["reason"], "语义适用：原因" + selected["id"])


class EvidenceTests(unittest.TestCase):
    def test_quote_is_verified_against_feedback(self):
        lesson = {"evidenceQuote": "先给结论", "evidenceKind": "explicit"}
        evidence = capture(lesson, "请先给结论，再展开", "chat", "answer")
        self.assertEqual(evidence["quote"], "先给结论")
        self.assertEqual(evidence["kind"], "explicit")
        self.assertEqual(lesson, {})

    def test_fabricated_quote_is_replaced_and_downgraded(self):
        evidence = capture({"evidenceQuote": "永远用英文", "evidenceKind": "explicit"}, "简短一些", "c", "a")
        self.assertEqual(evidence["quote"], "简短一些")
        self.assertEqual(evidence["kind"], "inferred")
