import asyncio
import copy
from contextlib import closing
import unittest

import httpx

from lunar_api.loop.storage.store import Store
from tests.loop import test_playground as fixtures
from tests.loop.test_services import memory


class FullResetTests(unittest.IsolatedAsyncioTestCase):
    asyncTearDown = fixtures.PlaygroundTests.asyncTearDown

    async def asyncSetUp(self):
        await fixtures.PlaygroundTests.asyncSetUp(self)
        chat = self.store.state["conversations"][0]
        chat["messages"] = [{"id":"old-message","role":"user","content":"旧的演示消息"}]
        self.store.state["memories"] = [memory("old-memory")]
        self.store.state["proposals"] = [{"id":"old-proposal","conversationId":chat["id"],"activated":False}]
        self.store.save()
        await self.client.post('/api/rsi/evolution/playground',json=self.inputs)
        self.repository.episode({"question":"旧的失败经验"})

    async def test_reset_clears_all_page_records_and_restores_baseline_persistently(self):
        response = await self.client.post('/api/rsi/reset')
        self.assertEqual(response.status_code,200)
        state = response.json()
        self.assertEqual(len(state["conversations"]),1)
        self.assertEqual(state["conversations"][0]["messages"],[])
        self.assertEqual(state["memories"],[])
        self.assertEqual(state["proposals"],[])
        self.assertEqual(self.repository.head()["id"],"baseline-v0")
        self.assertIsNone(self.repository.head().get("workflow"))
        self.assertEqual(self.repository.runs(),[])
        self.assertEqual(self.repository.events(),[])
        self.assertEqual(self.repository.episodes(),[])
        self.assertEqual(self.repository.trials(),[])
        self.assertEqual(Store(self.directory).state,self.store.state)
        demo=(await self.client.get('/api/rsi/evolution/playground')).json()
        self.assertEqual(len(demo["cases"]),4)
        self.assertEqual(demo["preview"]["sources"],demo["baselinePreview"]["sources"])
        self.assertEqual(self.ai.prompts,[])

    async def test_reset_failure_restores_chat_cache_and_all_sqlite_tables(self):
        before=copy.deepcopy(self.store.state)
        with closing(self.repository.connect()) as db, db:
            db.execute("CREATE TRIGGER block_reset BEFORE DELETE ON evolution_trials BEGIN SELECT RAISE(ABORT,'test reset failure'); END;")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app,raise_app_exceptions=False),
                                     base_url='http://127.0.0.1:4319',headers={'Origin':'http://127.0.0.1:5100'}) as client:
            response=await client.post('/api/rsi/reset')
        self.assertEqual(response.status_code,500)
        self.assertEqual(self.store.state,before)
        self.assertEqual(Store(self.directory).state,before)
        self.assertEqual(self.repository.head()["id"],"playground-fixture")
        self.assertEqual(len(self.repository.runs()),1)
        self.assertTrue(self.repository.events())
        self.assertTrue(self.repository.episodes())
        self.assertTrue(self.repository.trials())

    async def test_active_optimizer_blocks_reset(self):
        self.ai.wait=asyncio.Event()
        self.service.start(kind='workflow')
        response=await self.client.post('/api/rsi/reset')
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.repository.head()["id"],"playground-fixture")

    async def test_active_interactive_answer_blocks_reset(self):
        self.ai.wait=asyncio.Event()
        running=asyncio.create_task(self.client.post('/api/rsi/evolution/playground',json={**self.inputs,'action':'answer'}))
        try:
            async with asyncio.timeout(2):
                while not self.ai.prompts:
                    await asyncio.sleep(.01)
            response=await self.client.post('/api/rsi/reset')
            self.assertEqual(response.status_code,409)
            self.assertEqual(self.repository.head()["id"],"playground-fixture")
        finally:
            self.ai.wait.set()
            await running
