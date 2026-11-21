import copy
import json
import re
import shutil
import unittest
from pathlib import Path
from uuid import uuid4
import httpx
from lunar_api.search.api import create_app
from lunar_api.search.storage.repository import Repository
from lunar_api.search.search.tools import BASE_SKILL
from tests.search.tools_service import ensure_tools
from tests.search.runtime_peer import RuntimePeer


class TestProvider:
    endpoint='http://test-provider'
    def __init__(self):self.calls=[]
    def public(self):return {'configured':True,'model':'browser-test-business-model','host':'local-test','provider':'test'}
    async def complete(self,messages):
        self.calls.append(copy.deepcopy(messages));data=json.loads(messages[-1]['content'])
        if messages[0]['content'].startswith('你是法律资料搜索 Agent 的意图路由器'):
            message=data['message'];context='\n'.join(m['content'] for m in data['history'] if m['role']=='user')+'\n'+message
            if message.strip() in ('你好','您好'):return json.dumps({'mode':'reply','content':'你好，可以直接告诉我需要检索什么资料。'},ensure_ascii=False)
            matches=re.findall('纽约州|新泽西州|加州|马萨诸塞州',context)
            if not matches:return json.dumps({'mode':'reply','content':'你希望检索哪个地区的资料？'},ensure_ascii=False)
            years=re.findall(r'20\d{2}',context)
            return json.dumps({'mode':'search','jurisdiction':matches[-1],'yearFrom':int(years[-1]) if years else 0,'topic':'合同 付款' if '付款' in context else '合同 交付'},ensure_ascii=False)
        return json.dumps({'conclusion':'根据实际取回的合成资料整理如下。','points':[{'text':d['text'],'citationIds':[d['id']]} for d in data['documents']],'limitations':'仅合成资料，未连接真实法律数据库。'},ensure_ascii=False)


class BusinessTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        ensure_tools()
        self.root=Path(__file__).resolve().parents[1]/'.cache'/'tests';self.directory=self.root/str(uuid4())
        self.repository=Repository(self.directory/'search.sqlite3');self.provider=TestProvider();self.app=create_app(self.repository,self.provider)
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://127.0.0.1:4321',headers={'Origin':'http://127.0.0.1:5100'})
    async def asyncTearDown(self):
        await self.client.aclose();self.assertEqual(self.directory.resolve().parent,self.root.resolve());shutil.rmtree(self.directory)
    async def test_business_executes_without_rsi_and_persists_outbox(self):
        result=await self.client.post('/api/legal/search',json={'taskId':'ny-delivery'})
        self.assertEqual(result.status_code,200);data=result.json()
        self.assertEqual(data['skillId'],BASE_SKILL['id']);self.assertEqual(len(self.provider.calls),1)
        self.assertEqual(data['trace'][0]['input']['filters'],{})
        self.assertEqual(len(Repository(self.repository.path).pending()),1)
    async def test_private_execution_is_not_http_and_invalid_skill_is_rejected(self):
        self.assertEqual((await self.client.post('/internal/execute',json={})).status_code,404)
        async with RuntimePeer(self.app) as peer:
            value={'taskId':'ny-delivery','skill':{'id':'bad','name':'bad','reason':'bad','steps':[{'tool':'execute_python'}]}}
            self.assertEqual((await peer.post('/internal/execute',json=value)).status_code,400)
        self.assertEqual(self.provider.calls,[])

    async def test_business_frontend_origin_and_readonly_request_snapshot(self):
        denied=await self.client.post('/api/legal/search',json={'taskId':'ny-delivery'},headers={'Origin':'http://127.0.0.1:4317'})
        self.assertEqual(denied.status_code,403)
        result=(await self.client.post('/api/legal/search',json={'taskId':'ny-delivery'})).json()
        saved=await self.client.get('/api/legal/searches/'+result['id'])
        self.assertEqual(saved.status_code,200);self.assertEqual(saved.json(),result)
        self.assertEqual(len(self.provider.calls),1)
        self.assertEqual((await self.client.get('/api/legal/searches/unknown')).status_code,404)
