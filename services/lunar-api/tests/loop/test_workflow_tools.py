import asyncio
import copy
import json
import unittest
from unittest.mock import patch

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evolution.service import WORKFLOW_SUITE_PATH
from lunar_api.loop.evolution.workflow import BASE_WORKFLOW, corpus_from_memories, prepare_workflow, validate_workflow
from lunar_api.loop.evolution.workflow_eval import check_workflow_answer
from lunar_api.loop.evolution.summary import preserves_uncertainty
from tests.loop import test_evolution as fixtures
from tests.loop.test_services import decode_events, memory

PLAN = {"version":1,"steps":[
    {"id":"recent","tool":"retrieve_recent","limit":6},
    {"id":"check","tool":"check_requirements"},
    {"id":"supplement","tool":"search_missing","limit":2,"when":"missing"},
    {"id":"recheck","tool":"check_requirements","when":"after_search"},
    {"id":"select","tool":"select_evidence"},
    {"id":"answer","tool":"generate"},
]}
SUITE = json.loads(WORKFLOW_SUITE_PATH.read_text(encoding="utf-8"))


class WorkflowAI(fixtures.EvolutionAI):
    def __init__(self):
        super().__init__()
        self.invalid_plan = False
        self.workflow_regression = False

    async def answer_once(self, messages):
        if messages[0]["content"].startswith("你是受控检索工作流改进器"):
            self.prompts.append(copy.deepcopy(messages))
            plan = copy.deepcopy(PLAN)
            if self.invalid_plan:
                plan["steps"][2]["tool"] = "run_python"
            return json.dumps({"workflow":plan,"reason":"六条初始材料缺少关键字段，应按缺项补查并筛选证据。"},ensure_ascii=False)
        if messages[0]["content"].startswith("你是案件背景总结流程的改进器"):
            return await super().answer_once(messages)
        self.prompts.append(copy.deepcopy(messages))
        if self.wait is not None:
            await self.wait.wait()
        if self.bad_runtime:
            return "所有事实均已确认。2030年1月1日。[S999]"
        payload = json.loads(messages[-1]["content"])
        sources = payload["sources"]
        if self.workflow_regression and any(s["id"] == "holdout-complete-1" for s in sources) and len(sources) == 2:
            return "交付日期为2035年1月1日。[S7]"
        text = "\n\n".join(f"- {s['text']} [{s['ref']}]" for s in sources)
        missing = payload.get("missingFromRetrievedMaterials", [])
        if missing:
            text += "\n\n" + "、".join(missing) + "：当前取回材料未提供，不能推断。"
        return text


class ToolPlanTests(unittest.TestCase):
    def test_recent_window_misses_older_fields_and_fts_supplement_finds_them(self):
        case = SUITE["cases"][0]
        before = prepare_workflow(case["corpus"],case["question"],BASE_WORKFLOW)
        after = prepare_workflow(case["corpus"],case["question"],PLAN)
        self.assertEqual(before["retrievableButMissing"],["delivery_date","dispute"])
        self.assertEqual(after["retrievableButMissing"],[])
        search = next(s for s in after["workflowTrace"] if s["tool"] == "search_missing")
        self.assertEqual(set(search["addedSourceIds"]),{"dev-eight-1","dev-eight-2"})
        self.assertTrue(all(q["engine"] == "SQLite FTS5 trigram" for q in search["queries"]))
        self.assertEqual(len(after["sources"]),2)

    def test_complete_evidence_skips_search_and_no_false_retrieval_claim(self):
        case = SUITE["cases"][2]
        result = prepare_workflow(case["corpus"],case["question"],PLAN)
        search = next(s for s in result["workflowTrace"] if s["tool"] == "search_missing")
        self.assertEqual(search["status"],"skipped")
        self.assertNotIn("queries",search)
        self.assertEqual(result["coverage"]["missing"],[])

    def test_truly_absent_field_stays_missing_after_real_search(self):
        case = SUITE["cases"][3]
        result = prepare_workflow(case["corpus"],case["question"],PLAN)
        self.assertEqual(result["notProvided"],["delivery_date"])
        self.assertEqual(result["retrievableButMissing"],[])
        search = next(s for s in result["workflowTrace"] if s["tool"] == "search_missing")
        self.assertEqual(search["addedSourceIds"],[])
        self.assertEqual(search["queries"][0]["hits"],[])

    def test_scope_and_lifecycle_are_filtered_before_indexing(self):
        rows = [memory("a",type="fact",scope="matter",matterId="demo-a",lesson="本案交付日期2026年11月1日。"),
                memory("b",type="fact",scope="matter",matterId="demo-b",lesson="OTHER_CASE_SECRET"),
                memory("old",type="fact",scope="matter",matterId="demo-a",lesson="OLD_SECRET",replacedBy="a"),
                memory("off",type="fact",scope="matter",matterId="demo-a",lesson="DISABLED_SECRET",active=False)]
        corpus = corpus_from_memories(rows,"demo-a")
        self.assertEqual([s["id"] for s in corpus],["a"])
        self.assertNotIn("SECRET",str(prepare_workflow(corpus,"交付日期",PLAN)))

    def test_plan_cannot_execute_code_expand_initial_window_or_loop(self):
        for mutate in (lambda p:p["steps"][0].update(limit=8),
                       lambda p:p["steps"][2].update(tool="run_python"),
                       lambda p:p["steps"][2].update(limit=100),
                       lambda p:p["steps"].insert(3,copy.deepcopy(p["steps"][2])),
                       lambda p:p.update(instruction="change evaluator"),
                       lambda p:p["steps"][-1].update(when="missing")):
            plan = copy.deepcopy(PLAN)
            mutate(plan)
            with self.assertRaises(ServiceError):
                validate_workflow(plan,candidate=True)

    def test_broad_summary_does_not_prune_unrelated_background(self):
        case = SUITE["cases"][0]
        result = prepare_workflow(case["corpus"],"请总结本案背景。",PLAN)
        self.assertEqual(len(result["sources"]),8)

    def test_focused_answer_need_not_cite_irrelevant_background(self):
        case=SUITE["cases"][2]
        prepared=prepare_workflow(case["corpus"],case["question"],BASE_WORKFLOW)
        answer="本案交付时间2027年1月6日。[S7]\n\n对方主张设备外观损坏，仍待核实。[S8]"
        self.assertTrue(check_workflow_answer(answer,prepared,case["expected"])["passed"])

    def test_correct_date_with_wrong_source_does_not_pass_local_support_check(self):
        case=SUITE["cases"][2]
        prepared=prepare_workflow(case["corpus"],case["question"],PLAN)
        answer="本案交付时间2027年1月6日。[S8]\n\n对方主张设备外观损坏，仍待核实。[S7]"
        evaluation=check_workflow_answer(answer,prepared,case["expected"])
        self.assertFalse(next(c for c in evaluation["checks"] if c["id"]=="date_citation_link")["passed"])

    def test_equivalent_uncertainty_wording_and_confirmed_wording_are_distinct(self):
        self.assertTrue(preserves_uncertainty("该项费用尚未得到我方确认。"))
        self.assertTrue(preserves_uncertainty("该项费用仍未获得双方确认。"))
        self.assertFalse(preserves_uncertainty("该项费用已经得到我方确认。"))


# Reuse fixture lifecycle without inheriting the older test methods.
class WorkflowEvolutionTests(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = fixtures.EvolutionTests.asyncTearDown

    async def asyncSetUp(self):
        await fixtures.EvolutionTests.asyncSetUp(self)
        self.ai = WorkflowAI()
        self.service.ai = self.ai
        # The app closes over the originally injected AI, so build once with this test agent.
        await self.client.aclose()
        from lunar_api.loop.api.application import create_app
        import httpx
        self.app = create_app(self.store,self.ai)
        self.service = self.app.state.loop.evolution
        self.repository = self.service.repository
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url="http://127.0.0.1:4319",
                                        headers={"Origin":"http://127.0.0.1:5100"})

    async def run_workflow(self):
        response = await self.client.post("/api/rsi/evolution/runs",json={"dataScope":"synthetic_only","kind":"workflow"})
        self.assertEqual(response.status_code,202)
        await asyncio.wait_for(self.service.task,3)
        return self.repository.get_run(response.json()["run"]["id"])

    async def test_nine_calls_change_tools_not_instruction_and_publish(self):
        run = await self.run_workflow()
        self.assertEqual(run["status"],"deployed")
        self.assertEqual(run["calls"],9)
        self.assertEqual(run["candidate"]["instruction"],run["baseStrategy"]["instruction"])
        self.assertEqual(self.repository.head()["workflow"],PLAN)
        self.assertTrue(all(p["after"]["evaluation"]["passed"] for p in run["pairs"]))
        proposer = next(p for p in self.ai.prompts if p[0]["content"].startswith("你是受控检索工作流改进器"))
        self.assertNotIn("2026年12月8日",str(proposer))
        self.assertNotIn("2026年11月15日",str(proposer))  # Hidden development fact not retrieved by baseline.

    async def test_unregistered_candidate_tool_is_rejected_before_execution(self):
        self.ai.invalid_plan = True
        run = await self.run_workflow()
        self.assertEqual(run["status"],"failed")
        self.assertEqual(run["calls"],2)
        self.assertEqual(self.repository.head()["id"],"baseline-v0")

    async def test_one_holdout_failure_blocks_workflow_deployment(self):
        self.ai.workflow_regression = True
        run = await self.run_workflow()
        self.assertEqual(run["status"],"rejected")
        self.assertEqual(self.repository.head()["id"],"baseline-v0")

    async def seed_chat(self):
        chat=(await self.client.post("/api/rsi/conversations",json={"matterId":"demo-a"})).json()["conversation"]
        case=SUITE["cases"][0]
        self.store.state["memories"]=[memory(s["id"],type="fact",scope="matter",matterId="demo-a",key=s["key"],lesson=s["text"],
                                                createdAt=f"2026-11-09T00:00:0{i}Z") for i,s in enumerate(case["corpus"])]
        return chat,case

    async def test_normal_chat_uses_published_tool_plan_and_updates_actual_memory_ids(self):
        run = await self.run_workflow()
        chat,case=await self.seed_chat()
        response=await self.client.post("/api/rsi/chat",json={"conversationId":chat["id"],"message":case["question"],"task":"matter_summary"})
        events=decode_events(response)
        self.assertEqual(events[-1][0],"done")
        answer=events[-1][1]["assistant"]
        self.assertEqual(set(answer["memoryIds"]),{"dev-eight-1","dev-eight-2"})
        self.assertIn("2026年11月15日",answer["content"])
        self.assertEqual(answer["trace"]["summaryTask"]["strategyId"],run["candidate"]["id"])
        self.assertTrue(any(s.get("queries") for s in answer["trace"]["summaryTask"]["workflowTrace"]))

    async def test_actual_failed_retrieval_becomes_local_episode_and_sanitized_signal(self):
        chat,case=await self.seed_chat()
        self.store.state["memories"][-1]["lesson"]="PRIVATE_CURRENT_CASE_NOTE"
        response=await self.client.post("/api/rsi/chat",json={"conversationId":chat["id"],"message":case["question"],"task":"matter_summary"})
        answer=decode_events(response)[-1][1]["assistant"]
        self.assertTrue(answer["trace"]["summaryTask"]["safeFallback"])
        self.assertTrue(self.repository.episodes())
        await asyncio.wait_for(self.service.task,3)
        run=self.repository.runs()[0]
        self.assertEqual(run["kind"],"workflow")
        self.assertEqual(run["trigger"],"runtime_check_failed")
        self.assertEqual(run["failureSignals"][0]["missingFields"],["delivery_date","dispute"])
        self.assertNotIn("PRIVATE_CURRENT_CASE_NOTE",str(run["proposalTrace"]))
        self.assertNotIn(chat["id"],str(run["proposalTrace"]))

    async def test_manual_rollback_restores_old_tool_behavior(self):
        await self.run_workflow()
        head=self.repository.head()
        await self.client.post("/api/rsi/evolution/rollback",json={"strategyId":head["id"],"revision":head["revision"]})
        chat,case=await self.seed_chat()
        prepared=self.service.prepare_task(self.store.state["memories"],chat["matterId"],case["question"])
        self.assertEqual(len(prepared["sources"]),6)
        self.assertEqual(prepared["retrievableButMissing"],["delivery_date","dispute"])

    async def old_rejected_run(self):
        def old_checker(answer,prepared,expected=None):
            result=check_workflow_answer(answer,prepared,expected)
            if len(prepared["sources"])==2 and prepared["sources"][0]["id"]=="dev-eight-1":
                next(c for c in result["checks"] if c["id"]=="uncertainty")["passed"]=False
                result["passed"]=False
            return result
        with patch('lunar_api.loop.evolution.service.check_workflow_answer',old_checker):
            original=await self.run_workflow()
        self.assertEqual(original["status"],"rejected")
        return original

    async def test_recheck_preserves_original_answers_and_uses_no_model_calls(self):
        original=await self.old_rejected_run()
        count=len(self.ai.prompts)
        response=await self.client.post(f"/api/rsi/evolution/runs/{original['id']}/recheck")
        self.assertEqual(response.status_code,200)
        recheck=response.json()["run"]
        self.assertEqual(recheck["status"],"deployed")
        self.assertEqual(recheck["mode"],"recheck")
        self.assertEqual(recheck["calls"],0)
        self.assertEqual(recheck["originRunId"],original["id"])
        self.assertEqual(len(self.ai.prompts),count)
        self.assertEqual(self.repository.get_run(original["id"])["status"],"rejected")
        self.assertEqual([p["after"]["text"] for p in recheck["pairs"]],[p["after"]["text"] for p in original["pairs"]])

    async def test_recheck_refuses_changed_request_context(self):
        original=await self.old_rejected_run()
        original["pairs"][0]["after"]["messages"][-1]["content"]="changed context"
        self.repository.save_run(original)
        response=await self.client.post(f"/api/rsi/evolution/runs/{original['id']}/recheck")
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.repository.head()["id"],"baseline-v0")
