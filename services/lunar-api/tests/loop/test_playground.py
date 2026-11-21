import asyncio
import copy
import unittest

from lunar_api.loop.evolution.repository import EvolutionRepository
from lunar_api.loop.evolution.summary import model_identity
from lunar_api.loop.storage.store import now
from tests.loop import test_workflow_tools as fixtures


class PlaygroundTests(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = fixtures.WorkflowEvolutionTests.asyncTearDown

    async def asyncSetUp(self):
        await fixtures.WorkflowEvolutionTests.asyncSetUp(self)
        head = self.repository.head()
        candidate = {"id":"playground-fixture", "instruction":head["instruction"], "workflow":copy.deepcopy(fixtures.PLAN),
                     "parentId":head["id"], "model":model_identity(self.ai)}
        self.repository.finish({"id":"fixture-run", "createdAt":now(), "baseStrategy":head},candidate)
        self.catalog = (await self.client.get('/api/rsi/evolution/playground')).json()
        self.inputs = self.catalog["defaultInput"]

    async def send(self, **changes):
        return await self.client.post('/api/rsi/evolution/playground',json={**copy.deepcopy(self.inputs), **changes})

    async def test_preview_runs_real_fts_without_model_and_preserves_strategy(self):
        self.assertTrue(self.catalog["preview"]["workflowTrace"])
        before=(await self.send(plan="baseline")).json()
        after=(await self.send(plan="current")).json()
        self.assertEqual(before["retrievableButMissing"],["delivery_date","dispute"])
        self.assertEqual(after["retrievableButMissing"],[])
        self.assertEqual([s["ref"] for s in after["sources"]],["S1","S2"])
        self.assertEqual(self.ai.prompts,[])
        self.assertEqual(after["calls"],0)
        self.assertEqual(after["workflowTrace"][-1]["status"],"ready")
        self.assertEqual(self.repository.head()["id"],"playground-fixture")

    async def test_edited_material_goes_to_one_answer_call_and_persists_separately(self):
        materials=copy.deepcopy(self.inputs["materials"])
        materials[0]["text"]="本案合同约定的交付日期为2027年2月20日。"
        chats=copy.deepcopy(self.store.state)
        result=(await self.send(action="answer",materials=materials)).json()
        self.assertEqual(result["calls"],1)
        self.assertEqual(len(self.ai.prompts),1)
        self.assertIn("2027年2月20日",result["text"])
        self.assertNotIn("2026年11月15日",str(result["messages"]))
        self.assertTrue(result["evaluation"]["passed"])
        self.assertEqual(self.store.state,chats)
        saved=EvolutionRepository(self.store.path).trials()[0]
        self.assertEqual(saved["materials"][0]["text"],materials[0]["text"])

    async def test_unchecked_date_is_not_sent_or_recalled(self):
        materials=copy.deepcopy(self.inputs["materials"])
        materials[0]["enabled"]=False
        result=(await self.send(action="answer",materials=materials)).json()
        self.assertEqual(result["notProvided"],["delivery_date"])
        self.assertNotIn("2026年11月15日",str(result["messages"]))
        self.assertIn("未提供",result["text"])

    async def test_all_disabled_uses_no_model(self):
        materials=[{**m,"enabled":False} for m in self.inputs["materials"]]
        result=(await self.send(action="answer",materials=materials)).json()
        self.assertEqual(result["calls"],0)
        self.assertTrue(result["noSources"])
        self.assertEqual(self.ai.prompts,[])

    async def test_bad_input_is_rejected_without_calling_model(self):
        for changes in ({"plan":"arbitrary"},{"action":"deploy"},{"caseId":"real-case"},
                        {"materials":self.inputs["materials"][:-1]},
                        {"materials":[self.inputs["materials"][0]]*8}):
            response=await self.send(**changes)
            self.assertEqual(response.status_code,400)
        self.assertEqual(self.ai.prompts,[])

    async def test_failed_demo_check_does_not_rollback_or_start_optimizer(self):
        self.ai.bad_runtime=True
        result=(await self.send(action="answer")).json()
        self.assertFalse(result["evaluation"]["passed"])
        self.assertEqual(result["calls"],1)
        self.assertEqual(self.repository.head()["id"],"playground-fixture")
        self.assertIsNone(self.service.task)

    async def test_concurrent_demo_is_rejected(self):
        self.ai.wait=asyncio.Event()
        first=asyncio.create_task(self.send(action="answer"))
        try:
            async with asyncio.timeout(2):
                while not self.ai.prompts:
                    await asyncio.sleep(.01)
            duplicate=await self.send()
            self.assertEqual(duplicate.status_code,409)
        finally:
            self.ai.wait.set()
            await first

    async def test_restart_preserves_attempt_count_without_retry(self):
        self.repository.save_trial({"id":"interrupted-demo","createdAt":now(),"status":"running","calls":1})
        self.repository.interrupt_pending()
        saved=self.repository.trials()[0]
        self.assertEqual(saved["status"],"interrupted")
        self.assertEqual(saved["calls"],1)
        self.assertEqual(self.ai.prompts,[])
