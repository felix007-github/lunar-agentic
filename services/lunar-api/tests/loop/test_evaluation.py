import copy
import unittest
from unittest.mock import patch

from lunar_api.loop.evaluation.runner import (BudgetProvider, DEFAULT_CASES, evaluate_case, load_suite,
                            markdown_report, rubric, run_suite)


class EvaluationTests(unittest.IsolatedAsyncioTestCase):
    async def test_offline_suite_has_twenty_cases_and_never_initializes_provider(self):
        suite = load_suite(DEFAULT_CASES)
        self.assertEqual(len(suite["cases"]), 20)
        with patch("lunar_api.loop.evaluation.runner.Provider", side_effect=AssertionError("No model calls allowed")):
            report = await run_suite(suite)
        self.assertTrue(all(c["passed"] for c in report["results"]))
        self.assertTrue(all(c["modelEffect"] == "not_measured" for c in report["results"]))
        self.assertEqual(report["modelCalls"], 0)
        self.assertEqual(report["qualityConclusion"], "not_established")
        rendered = markdown_report(report)
        self.assertIn("预置替身，模型未测", rendered)
        self.assertIn("### 用户输入", rendered)
        self.assertIn("### 提取出的记忆", rendered)
        self.assertIn("### 本轮实际使用的记忆", rendered)
        self.assertIn("本报告没有真实模型回答", rendered)

    async def test_live_wrong_extraction_fails_and_does_not_receive_expected_answers(self):
        case = load_suite(DEFAULT_CASES)["cases"][0]
        class WrongAgent:
            async def observe(self, messages):
                self.messages = messages
                return {"skip": True, "reason": "故意错误的测试替身"}
        ai = WrongAgent()
        result = await evaluate_case(case, "live", ai)
        self.assertFalse(result["passed"])
        self.assertEqual(ai.messages, case["messages"])
        self.assertNotIn("fixture", str(ai.messages))
        self.assertTrue(any(c["stage"] == "提取" and not c["passed"] for c in result["checks"]))

    async def test_wrong_recall_and_wrong_format_are_reported_separately(self):
        case = next(c for c in load_suite(DEFAULT_CASES)["cases"] if c["id"] == "recall_paraphrase")
        class WrongAgent:
            async def assess_memories(self, query, memories):
                return {m["id"]: {"applicable": False, "reason": "测试错误选择"} for m in memories}
            async def generate(self, messages):
                yield "done", {"text": "只有一段，不是三个要点。"}
        result = await evaluate_case(case, "live", WrongAgent())
        self.assertFalse(result["passed"])
        failed = {c["stage"] for c in result["checks"] if not c["passed"]}
        self.assertIn("召回", failed)
        self.assertIn("执行", failed)
        self.assertEqual(result["answers"]["reviewStatus"], "pending_human_review")

    async def test_failure_in_one_case_does_not_skip_remaining_cases(self):
        suite = copy.deepcopy(load_suite(DEFAULT_CASES))
        suite["cases"] = [suite["cases"][0], suite["cases"][1]]
        suite["cases"][0]["fixture"]["evidenceQuote"] = "伪造证据"
        report = await run_suite(suite)
        self.assertFalse(report["results"][0]["passed"])
        self.assertTrue(report["results"][1]["passed"])

    async def test_budget_refuses_extra_model_call(self):
        class Raw:
            model = "test"
            async def complete(self, messages):
                return "ok"
        provider = BudgetProvider(Raw(), 1)
        self.assertEqual(await provider.complete([]), "ok")
        with self.assertRaises(RuntimeError):
            await provider.complete([])
        self.assertEqual(provider.calls, 1)

    def test_mechanical_rubrics_do_not_score_general_quality(self):
        self.assertTrue(rubric("- 一\n- 二\n- 三", "three_points"))
        self.assertFalse(rubric("- 一\n- 二", "three_points"))
        self.assertTrue(rubric("1. 第一项\n   - 子项一\n   - 子项二\n2. 第二项\n3. 第三项", "three_points"))
        self.assertFalse(rubric("- 一\n  - 子项\n- 二\n- 三\n- 四", "three_points"))
        self.assertTrue(rubric("第一段。\n\n第二段。", "two_paragraphs"))
        self.assertFalse(rubric("- 第一项\n\n- 第二项", "two_paragraphs"))
        self.assertTrue(rubric("| 项目 | 内容 |\n| --- | --- |\n| A | B |", "table"))
