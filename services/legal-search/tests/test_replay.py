import copy
import unittest
import httpx

from tests import test_agent as fixtures


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.BusinessTests.asyncSetUp
    asyncTearDown=fixtures.BusinessTests.asyncTearDown

    async def peer_replay(self,source,state,**overrides):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://127.0.0.1:4321',headers={'X-Agent-Service':'rsi-memory'}) as peer:
            return await peer.post('/internal/replay',json={'requestId':source['id'],'skill':state['currentSkill'],'replayVersion':state['replayVersion'],**overrides})

    async def test_replay_is_internal_and_does_not_edit_the_public_conversation(self):
        chat=(await self.client.post('/api/conversations',json={})).json()
        first=(await self.client.post('/api/chat',json={'conversationId':chat['id'],'requestId':'replay-first','message':'纽约州2024年起的合同交付资料。'})).json()
        source=(await self.client.post('/api/chat',json={'conversationId':chat['id'],'requestId':'replay-followup','message':'把刚才的内容简短一些。'})).json()['result']
        saved=copy.deepcopy(self.repository.conversation(chat['id']))
        state=(await self.client.get('/api/state')).json()
        self.assertEqual((await self.client.post('/internal/replay',json={})).status_code,403)
        response=await self.peer_replay(source,state);self.assertEqual(response.status_code,200,response.text)
        result=response.json()
        self.assertEqual(result['replayOf'],source['id'])
        self.assertEqual(result['messages'][:-1],source['messages'][:-1])
        self.assertEqual(result['messages'],self.provider.calls[-1])
        self.assertEqual(self.repository.conversation(chat['id']),saved)
        self.assertEqual(result['executionKind'],'evaluation')
        self.assertEqual((await self.client.get('/api/searches/'+result['id'])).status_code,404)

    async def test_changed_replay_version_and_non_search_sources_are_rejected(self):
        chat=(await self.client.post('/api/conversations',json={})).json()
        source=(await self.client.post('/api/chat',json={'conversationId':chat['id'],'requestId':'greeting','message':'你好'})).json()['result']
        state=(await self.client.get('/api/state')).json();calls=len(self.provider.calls)
        self.assertEqual((await self.peer_replay(source,state)).status_code,400)
        search=(await self.client.post('/api/search',json={'taskId':'ny-delivery'})).json();calls=len(self.provider.calls)
        self.assertEqual((await self.peer_replay(search,state,replayVersion='changed')).status_code,409)
        self.assertEqual(len(self.provider.calls),calls)
