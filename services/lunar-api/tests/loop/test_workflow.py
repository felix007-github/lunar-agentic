import copy
import json
import unittest
from unittest.mock import patch

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evaluation.importer import prepare_import
from lunar_api.loop.evaluation.runner import markdown_report
from lunar_api.loop.evaluation.workflow import ScriptedFlowAgent, acknowledgement_matches_product, run_workflow


class FixtureProvider:
    """No network: exercise the actual Agent and budget adapter with scripted text."""
    model = "test-provider-no-network"

    def __init__(self, config=None):
        self.ai = ScriptedFlowAgent()

    def public(self):
        return {"configured": True, "model": self.model}

    async def complete(self, messages):
        value = json.loads(messages[-1]["content"])
        if "messages" in value:
            result = await self.ai.observe(value["messages"])
        else:
            result = await self.ai.assess_memories(value["question"], value["memories"])
        return json.dumps(result, ensure_ascii=False)

    async def stream(self, messages):
        async for kind, item in self.ai.generate(messages):
            if kind == "delta":
                yield item["text"]


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    def test_known_manual_save_claims_are_regressions(self):
        self.assertFalse(acknowledgement_matches_product("该偏好适用于当前对话；新对话中建议再次说明。"))
        self.assertFalse(acknowledgement_matches_product("请通过相应设置功能配置。"))
        self.assertTrue(acknowledgement_matches_product("收到，以后按三个要点回答。保存结果以记忆面板为准。"))
    async def test_offline_runs_actual_api_worker_and_database_without_provider(self):
        with patch("lunar_api.loop.evaluation.workflow.Provider", side_effect=AssertionError("No gateway calls")):
            result = await run_workflow()
        self.assertEqual(len(result["results"]), 14)
        self.assertTrue(all(s["passed"] for s in result["results"]))
        self.assertEqual(result["modelCalls"], 0)
        self.assertEqual(len(result["workflowState"]["conversations"]), 3)
        self.assertEqual(len(result["workflowState"]["memories"]), 3)
        first, second, third = result["workflowState"]["memories"]
        self.assertEqual(first["replacedBy"], third["id"])
        self.assertEqual(second["replacedBy"], third["id"])
        self.assertTrue(second["rolledBackAt"])
        rollback = next(s for s in result["results"] if s["id"] == "rollback_update")
        self.assertEqual(rollback["rollback"]["restoredIds"], [first["id"]])
        self.assertTrue(third["active"])
        self.assertTrue(all(s["modelEffect"] == "not_measured" for s in result["results"]))
        self.assertIn("未预置有效记忆", markdown_report(result))

    async def test_observation_failure_is_visible_not_treated_as_learning_success(self):
        class SkipEverything(ScriptedFlowAgent):
            async def observe(self, messages):
                return {"skip": True, "reason": "故意漏提取的替身"}
        result = await run_workflow(agent=SkipEverything())
        learning = next(s for s in result["results"] if s["id"] == "learn")
        self.assertFalse(learning["passed"])
        self.assertEqual(result["workflowState"]["memories"], [])
        self.assertFalse(all(s["passed"] for s in result["results"]))

    async def test_real_agent_adapter_and_budget_can_complete_continuous_flow(self):
        with patch("lunar_api.loop.evaluation.workflow.Provider", FixtureProvider):
            result = await run_workflow("live", max_calls=32)
        self.assertTrue(all(s["passed"] for s in result["results"]))
        self.assertGreater(result["modelCalls"], 20)
        self.assertLessEqual(result["modelCalls"], 32)
        self.assertEqual(result["qualityConclusion"], "not_established")

    async def test_budget_exhaustion_reports_partial_failure(self):
        with patch("lunar_api.loop.evaluation.workflow.Provider", FixtureProvider):
            result = await run_workflow("live", max_calls=1)
        self.assertEqual(result["modelCalls"], 1)
        self.assertLess(len(result["results"]), 14)
        self.assertFalse(result["results"][-1]["passed"])
        self.assertIn("流程完整执行", result["results"][-1]["checks"][-1]["name"])

    async def test_flow_import_preserves_actual_records_and_isolates_display_copies(self):
        result = await run_workflow()
        state = {"conversations": [], "memories": [], "proposals": [], "version": 0}
        with self.assertRaises(ServiceError):
            prepare_import(state, result, "offline.json")
        result["mode"] = "live"  # Fixture for importer validation only; never published.
        plan = prepare_import(state, result, "test/report.json")
        self.assertEqual(len(plan["conversations"]), 3)
        self.assertTrue(all(m["scope"] == "conversation" for m in plan["memories"]))
        self.assertTrue(all(p["lesson"]["scope"] == "conversation" for p in plan["proposals"]))
        originals = [m["content"] for c in result["workflowState"]["conversations"] for m in c["messages"]]
        imported = [m["content"] for c in plan["conversations"] for m in c["messages"]]
        self.assertEqual(originals, imported)
        memory_ids = {m["id"] for m in plan["memories"]}
        self.assertTrue(all(not m.get("replacedBy") or m["replacedBy"] in memory_ids for m in plan["memories"]))
        again = prepare_import({**copy.deepcopy(plan), "version": 0}, result, "test/report.json")
        self.assertTrue(all(not items for items in again.values()))
