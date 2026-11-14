import asyncio
import copy
import json
import shutil
import sys
import unittest
from pathlib import Path
from uuid import uuid4

import httpx

# Integration tests load both packages; production services communicate exclusively over HTTP.
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'legal-search'/'src'))
from legal_search.api import create_app as create_business
from legal_search.storage.repository import Repository as BusinessRepository
from legal_search.search.tools import BASE_SKILL, validate_skill
from rsi_memory.api.application import create_app
from rsi_memory.legal.client import LegalClient
from rsi_memory.storage.store import Store

PLAN={'name':'保留检索范围的法律搜索','reason':'检索入参遗漏地区与年份，绑定请求约束并核对资料。','steps':[{'tool':'search_documents','bindConstraints':True,'limit':2},{'tool':'open_documents'},{'tool':'check_scope'},{'tool':'compose_summary'}]}


class LegalAI:
    def __init__(self):self.calls=[];self.bad_candidate=False;self.wait=None;self.model='controlled-rsi-model'
    def public(self):return {'configured':True,'model':self.model,'host':'controlled-test'}
    async def answer_once(self,messages):
        self.calls.append(copy.deepcopy(messages))
        if self.wait:await self.wait.wait()
        value=copy.deepcopy(PLAN)
        if self.bad_candidate:value['steps'][0]['bindConstraints']=False
        return json.dumps(value,ensure_ascii=False)


class BusinessProvider:
    endpoint='http://controlled-business-model'
    def __init__(self):self.calls=[];self.bad_citation=False;self.model='controlled-business-model';self.wait=None
    def public(self):return {'configured':True,'model':self.model,'host':'controlled-test','provider':'test'}
    async def complete(self,messages):
        self.calls.append(copy.deepcopy(messages))
        if self.wait:await self.wait.wait()
        docs=json.loads(messages[-1]['content'])['documents']
        return json.dumps({'conclusion':'基于本轮资料的受控测试总结。','points':[{'text':d['text'],'citationIds':['UNKNOWN' if self.bad_citation else d['id']]} for d in docs],'limitations':'合成资料测试，不对应真实法律依据。'},ensure_ascii=False)


class LegalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root=Path(__file__).resolve().parents[1]/'.cache'/'legal-tests';self.directory=self.root/str(uuid4())
        self.store=Store(self.directory/'rsi');self.ai=LegalAI();self.provider=BusinessProvider()
        self.business_repo=BusinessRepository(self.directory/'business'/'search.sqlite3')
        self.business=create_business(self.business_repo,self.provider)
        self.peer=LegalClient(transport=httpx.ASGITransport(app=self.business))
        self.app=create_app(self.store,self.ai,self.peer);self.service=self.app.state.legal
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),base_url='http://127.0.0.1:4319',headers={'Origin':'http://127.0.0.1:4318'})
        self.business_client=httpx.AsyncClient(transport=httpx.ASGITransport(app=self.business),base_url='http://127.0.0.1:4321',headers={'Origin':'http://127.0.0.1:4318'})
    async def asyncTearDown(self):
        await self.service.close();await self.client.aclose();await self.business_client.aclose()
        self.assertEqual(self.directory.resolve().parent,self.root.resolve());shutil.rmtree(self.directory)
    async def run_once(self):
        response=await self.client.post('/api/legal/runs',json={'dataScope':'synthetic_only'})
        self.assertEqual(response.status_code,202,response.text)
        await asyncio.wait_for(self.service.task,10)
        return self.service.repository.run(response.json()['run']['id'])
    async def search(self,task='nj-payment'):
        response=await self.business_client.post('/api/search',json={'taskId':task})
        self.assertEqual(response.status_code,200,response.text);return response.json()

    async def test_two_services_execute_propose_holdout_publish_and_next_request_uses_skill(self):
        before=copy.deepcopy(self.store.state);run=await self.run_once()
        self.assertEqual(run['status'],'published',run.get('reason'))
        self.assertLessEqual(run['calls'],9);self.assertEqual(run['calls'],len(self.ai.calls)+len(self.provider.calls))
        self.assertEqual(len(run['pairs']),4);self.assertNotIn('新泽西州',run['proposalTrace']['messages'][-1]['content'])
        self.assertEqual(run['pairs'][0]['before']['trace'][0]['input']['filters'],{})
        self.assertEqual(run['pairs'][0]['after']['trace'][0]['input']['filters'],{'jurisdiction':'纽约州','yearFrom':2024})
        self.assertTrue(all(p['after']['evaluation']['passed'] for p in run['pairs']))
        self.assertTrue(any(m['status']=='verified' for m in self.service.repository.memories()))
        result=await self.search();self.assertEqual(result['skillId'],run['candidate']['id']);self.assertTrue(result['evaluation']['passed'])
        self.assertEqual(self.store.state,before)
        self.assertNotEqual(self.store.path,self.business_repo.path)

    async def test_monitoring_event_is_idempotent_and_saved_to_review(self):
        result=await self.search('ny-delivery')
        for _ in range(2):
            response=await self.client.post('/internal/legal/events',json=result,headers={'Origin':'','X-Agent-Service':'legal-search'})
            # Empty Origin is still an explicit header and is treated as absent by the middleware.
            self.assertEqual(response.status_code,200,response.text)
        item=self.app.state.reviews.detail(response.json()['reviewId'])
        self.assertEqual(item['source']['kind'],'agent_run')
        lookup=await self.client.get('/api/review/requests/'+result['id'])
        self.assertEqual(lookup.status_code,200);self.assertEqual(lookup.json()['id'],item['id'])
        self.assertEqual((await self.client.get('/api/review/requests/missing')).status_code,404)
        self.assertEqual(len(self.app.state.reviews.listing()),1)
        self.assertTrue(self.business_repo.pending())
        self.business_repo.delivered(result['id']);self.assertEqual(self.business_repo.pending(),[])

    async def test_rejected_candidate_cannot_replace_business_skill(self):
        self.ai.bad_candidate=True;run=await self.run_once()
        self.assertEqual(run['status'],'rejected');self.assertEqual(self.business_repo.head()['id'],BASE_SKILL['id'])
    async def test_unknown_citations_reject_candidate_and_preserve_raw_response(self):
        self.provider.bad_citation=True;run=await self.run_once()
        self.assertEqual(run['status'],'rejected');self.assertIn('UNKNOWN',run['pairs'][0]['after']['raw'])
    async def test_malformed_proposal_is_not_silently_repaired(self):
        async def bad(_messages):return '{"tool":"execute_python"}'
        self.ai.answer_once=bad;run=await self.run_once()
        self.assertEqual(run['status'],'failed');self.assertEqual(run['proposalTrace']['raw'],'{"tool":"execute_python"}')
        self.assertEqual(self.business_repo.head()['id'],BASE_SKILL['id'])
    async def test_empty_results_do_not_call_model(self):
        await self.run_once();count=len(self.provider.calls);result=await self.search('ma-empty')
        self.assertEqual(result['calls'],0);self.assertEqual(len(self.provider.calls),count);self.assertTrue(result['evaluation']['passed'])
    async def test_rollback_changes_business_head_and_revokes_verified_memory(self):
        await self.run_once();head=self.business_repo.head()
        response=await self.client.post('/api/legal/rollback',json={'skillId':head['id'],'revision':head['revision']})
        self.assertEqual(response.status_code,200,response.text)
        self.assertFalse((await self.search('ny-delivery'))['evaluation']['passed'])
        self.assertTrue(any(m['status']=='rolled_back' for m in self.service.repository.memories()))
    async def test_running_job_blocks_rsi_reset_and_cancels_without_publishing(self):
        self.provider.wait=asyncio.Event();response=await self.client.post('/api/legal/runs',json={'dataScope':'synthetic_only'})
        await asyncio.sleep(.05);self.assertEqual((await self.client.post('/api/reset')).status_code,409)
        result=await self.client.post('/api/legal/runs/'+response.json()['run']['id']+'/cancel',json={})
        self.assertEqual(result.status_code,200);self.assertEqual(result.json()['status'],'interrupted')
        self.assertEqual(self.business_repo.head()['id'],BASE_SKILL['id'])
    async def test_rsi_reset_does_not_delete_independent_business_data(self):
        await self.run_once();head=self.business_repo.head()
        self.assertEqual((await self.client.post('/api/reset')).status_code,200)
        self.assertEqual(self.service.repository.runs(),[]);self.assertEqual(self.business_repo.head(),head)
    async def test_business_model_change_disables_previously_verified_skill(self):
        await self.run_once();self.provider.model='changed-model'
        state=(await self.business_client.get('/api/state')).json();self.assertIn('fallbackReason',state['currentSkill'])
        self.assertEqual((await self.client.post('/api/legal/runs',json={'dataScope':'synthetic_only'})).status_code,409)
    async def test_browser_cannot_call_internal_skill_publish_and_bad_schema_is_rejected(self):
        self.assertEqual((await self.business_client.post('/internal/publish',json={})).status_code,403)
        with self.assertRaises(Exception):validate_skill({**PLAN,'steps':[{'tool':'execute_python'}]})
        self.assertEqual((await self.client.post('/api/legal/runs',json={})).status_code,400)
