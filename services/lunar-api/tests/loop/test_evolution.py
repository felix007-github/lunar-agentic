import asyncio
import copy
import json
import shutil
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.evolution.repository import EvolutionRepository
from lunar_api.loop.evolution.summary import BASELINE, check_answer
from lunar_api.loop.storage.store import Store, now
from tests.loop.test_services import FakeAI, decode_events, memory


class EvolutionAI(FakeAI):
    def __init__(self):
        super().__init__()
        self.prompts = []
        self.perfect_baseline = False
        self.regression = False
        self.bad_runtime = False
        self.model = "fixed-test-model"
        self.wait = None

    def public(self):
        return {"configured": True, "model": self.model, "host": "synthetic-test"}

    async def answer_once(self, messages):
        self.prompts.append(copy.deepcopy(messages))
        if self.wait is not None:
            await self.wait.wait()
        if messages[0]["content"].startswith("你是案件背景总结流程的改进器"):
            return json.dumps({"instruction": "先逐条核对每条材料的陈述主体、否定和条件，再按原文覆盖全部材料并标注引用；不得补造事实。",
                               "reason": "开发回答遗漏了第二条材料，须按材料逐项检查。"}, ensure_ascii=False)
        data = json.loads(messages[-1]["content"])
        sources = data["sources"]
        candidate = not messages[1]["content"].endswith(BASELINE)
        if self.bad_runtime:
            return "确定全部已交付，日期为2030年1月1日。[S999]"
        if candidate and self.regression and sources and sources[0]["id"] == "h1":
            return "交付日期为2031年1月1日。[S1]"
        selected = sources if candidate or self.perfect_baseline else sources[:1]
        return "\n\n".join(f"- {s['text']} [{s['ref']}]" for s in selected)


class EvolutionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.store = Store(self.directory)
        self.ai = EvolutionAI()
        self.app = create_app(self.store, self.ai)
        self.service = self.app.state.loop.evolution
        self.repository = self.service.repository
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                       base_url="http://127.0.0.1:4319", headers={"Origin": "http://127.0.0.1:5100"})

    async def asyncTearDown(self):
        await self.service.close()
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    async def run_once(self):
        run = self.service.start()
        await asyncio.wait_for(self.service.task, 3)
        return self.repository.get_run(run["id"])

    async def test_paired_gate_auto_deploys_and_chat_store_save_preserves_strategy(self):
        self.store.state["conversations"][0]["messages"].append({"id":"private","role":"user","content":"PRIVATE_CHAT_DO_NOT_SEND"})
        run = await self.run_once()
        self.assertEqual(run["status"], "deployed")
        self.assertEqual(run["calls"], 9)
        self.assertEqual(len(run["pairs"]), 4)
        self.assertTrue(run["gate"]["passed"])
        self.assertEqual(self.repository.head()["id"], run["candidate"]["id"])
        proposer = next(p for p in self.ai.prompts if p[0]["content"].startswith("你是案件背景总结流程的改进器"))
        self.assertNotIn("2026年10月12日", str(proposer))
        self.assertNotIn("PRIVATE_CHAT_DO_NOT_SEND", str(self.ai.prompts))
        self.store.save()
        reopened = EvolutionRepository(Store(self.directory).path)
        self.assertEqual(reopened.head()["id"], run["candidate"]["id"])
        self.assertEqual(reopened.get_run(run["id"])["pairs"], run["pairs"])

    async def test_no_measured_improvement_is_rejected_even_if_all_answers_pass(self):
        self.ai.perfect_baseline = True
        run = await self.run_once()
        self.assertEqual(run["status"], "rejected")
        self.assertTrue(all(p["after"]["evaluation"]["passed"] for p in run["pairs"]))
        self.assertFalse(run["gate"]["checks"][-1]["passed"])
        self.assertEqual(self.repository.head()["id"], "baseline-v0")

    async def test_one_holdout_regression_blocks_an_average_improvement(self):
        self.ai.regression = True
        run = await self.run_once()
        self.assertEqual(run["status"], "rejected")
        self.assertFalse(run["gate"]["checks"][2]["passed"])
        self.assertEqual(self.repository.head()["id"], "baseline-v0")

    async def test_runtime_failure_reverts_strategy_and_returns_original_statements(self):
        run = await self.run_once()
        self.ai.bad_runtime = True
        sources = [{"id":"runtime-a","ref":"S1","text":"对方主张交付日期为2026年11月2日，我方尚未确认。"}]
        answer, trace = await self.service.summarize(sources, "请总结本案背景。", "chat-a")
        self.assertTrue(trace["safeFallback"])
        self.assertEqual(trace["rolledBackTo"], "baseline-v0")
        self.assertIn("我方尚未确认", answer)
        self.assertNotIn("2030年1月1日", answer)
        self.assertIn("2030年1月1日", trace["rawAnswer"])
        self.assertEqual(self.repository.head()["id"], "baseline-v0")
        self.assertIn("auto_rollback", [e["type"] for e in self.repository.events()])
        self.assertEqual(len(self.repository.runs()), 1)  # Existing run enforces the 24h auto cooldown.
        self.assertEqual(self.repository.get_run(run["id"])["status"], "deployed")  # Keep history, use events for later rollback.

    async def test_model_binding_falls_back_and_refuses_old_validation(self):
        await self.run_once()
        self.ai.model = "different-model"
        self.assertEqual(self.service.active()["id"], "baseline-v0")
        self.assertFalse(self.service.view()["modelCompatible"])
        response = await self.client.post("/api/rsi/evolution/runs", json={"dataScope":"synthetic_only"})
        self.assertEqual(response.status_code, 409)

    async def test_cancel_and_duplicate_start_are_bounded(self):
        self.ai.wait = asyncio.Event()
        first = await self.client.post("/api/rsi/evolution/runs", json={"dataScope":"synthetic_only"})
        self.assertEqual(first.status_code, 202)
        duplicate = await self.client.post("/api/rsi/evolution/runs", json={"dataScope":"synthetic_only"})
        self.assertEqual(duplicate.status_code, 409)
        identifier = first.json()["run"]["id"]
        result = await self.client.post(f"/api/rsi/evolution/runs/{identifier}/cancel")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.repository.get_run(identifier)["status"], "interrupted")
        self.assertEqual(self.repository.head()["id"], "baseline-v0")

    async def test_restart_marks_pending_interrupted_without_new_calls(self):
        run = {"id":"interrupted","createdAt":now(),"status":"running","calls":4}
        self.repository.save_run(run)
        self.repository.interrupt_pending()
        self.assertEqual(self.repository.get_run("interrupted")["status"], "interrupted")
        self.assertEqual(self.ai.prompts, [])

    async def test_stale_publication_cannot_overwrite_newer_pointer(self):
        head = self.repository.head()
        run = {"id":"stale","createdAt":now(),"status":"running","baseStrategy":{**head,"revision":-1}}
        self.repository.finish(run, {"id":"should-not-deploy","instruction":"wrong"})
        self.assertEqual(self.repository.get_run("stale")["status"], "rejected")
        self.assertEqual(self.repository.head()["id"], "baseline-v0")

    async def test_publication_transaction_cannot_leave_strategy_without_report(self):
        head = self.repository.head()
        run = {"id":"broken","createdAt":now(),"status":"running","baseStrategy":head}
        with closing(self.repository.connect()) as db, db:
            db.execute("CREATE TRIGGER fail_report BEFORE INSERT ON evolution_runs BEGIN SELECT RAISE(ABORT,'test failure'); END;")
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.finish(run, {"id":"uncommitted","parentId":head["id"],"instruction":"uncommitted"})
        self.assertEqual(self.repository.head()["id"], "baseline-v0")
        with closing(self.repository.connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM evolution_strategies WHERE id='uncommitted'").fetchone()[0], 0)

    async def test_manual_rollback_requires_current_revision(self):
        await self.run_once()
        head = self.repository.head()
        stale = await self.client.post("/api/rsi/evolution/rollback", json={"strategyId":head["id"],"revision":head["revision"]-1})
        self.assertEqual(stale.status_code, 409)
        ok = await self.client.post("/api/rsi/evolution/rollback", json={"strategyId":head["id"],"revision":head["revision"]})
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.repository.head()["id"], "baseline-v0")

    async def test_real_chat_task_uses_same_strategy_and_only_current_active_case_facts(self):
        run = await self.run_once()
        chat = (await self.client.post("/api/rsi/conversations",json={"matterId":"demo-a"})).json()["conversation"]
        self.store.state["memories"] = [memory("a",type="fact",scope="matter",matterId="demo-a",lesson="A案日期2026年11月2日。"),
                                        memory("b",type="fact",scope="matter",matterId="demo-b",lesson="B_PRIVATE_BACKGROUND"),
                                        memory("old",type="fact",scope="matter",matterId="demo-a",lesson="OLD_BACKGROUND",replacedBy="a")]
        response = await self.client.post("/api/rsi/chat",json={"conversationId":chat["id"],"message":"请总结本案背景。","task":"matter_summary"})
        events = decode_events(response)
        self.assertEqual(events[-1][0], "done")
        answer = events[-1][1]["assistant"]
        self.assertEqual(answer["trace"]["summaryTask"]["strategyId"], run["candidate"]["id"])
        self.assertEqual(answer["memoryIds"], ["a"])
        self.assertNotIn("B_PRIVATE_BACKGROUND", str(answer["trace"]["messages"]))
        self.assertNotIn("OLD_BACKGROUND", str(answer["trace"]["messages"]))
        self.assertIn("A案日期", answer["content"])
        self.assertNotIn("autoMemory", answer)
        self.assertEqual(len(self.ai.prompts), 10)

    async def test_no_sources_needs_no_call_and_memory_off_is_respected(self):
        chat = (await self.client.post("/api/rsi/conversations",json={"matterId":"demo-a"})).json()["conversation"]
        response = await self.client.post("/api/rsi/chat",json={"conversationId":chat["id"],"message":"请总结本案背景。"})
        answer = decode_events(response)[-1][1]["assistant"]
        self.assertTrue(answer["trace"]["summaryTask"]["noSources"])
        self.assertEqual(self.ai.prompts, [])
        disabled = await self.client.post("/api/rsi/chat",json={"conversationId":chat["id"],"message":"请总结本案背景。","useMemory":False})
        self.assertEqual(disabled.status_code, 400)
        self.assertEqual((await self.client.post("/api/rsi/evolution/runs",json={"dataScope":"existing_chats"})).status_code, 400)

    async def test_failed_first_summary_automatically_starts_bounded_synthetic_run(self):
        self.ai.bad_runtime = True
        _, trace = await self.service.summarize([{"id":"actual","ref":"S1","text":"ACTUAL_PRIVATE_BACKGROUND"}],"请总结本案背景。","actual-chat")
        self.assertTrue(trace["safeFallback"])
        self.assertIsNotNone(self.service.task)
        self.ai.bad_runtime = False
        await asyncio.wait_for(self.service.task, 3)
        run = self.repository.runs()[0]
        self.assertEqual(run["trigger"], "runtime_check_failed")
        self.assertEqual(run["calls"], 9)
        self.assertNotIn("ACTUAL_PRIVATE_BACKGROUND", str(self.ai.prompts[1:]))


class SummaryCheckTests(unittest.TestCase):
    def test_unknown_date_or_reference_and_lost_qualification_fail(self):
        sources = [{"ref":"S1","text":"对方主张日期为2026年11月2日，我方尚未确认。"}]
        result = check_answer("已确认2027年11月2日。 [S2]", sources)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["failed"]), 5)

    def test_chinese_and_iso_dates_are_equivalent(self):
        result = check_answer("日期为 2026-11-02。[S1]", [{"ref":"S1","text":"日期2026年11月2日。"}],
                              [{"id":"date","label":"日期", "date":"2026-11-02"}])
        self.assertTrue(result["passed"])
