from contextlib import closing
import json
from tests.search import recorded_executions
import unittest
from uuid import uuid4
from lunar_api.search.storage.repository import Repository
from lunar_api.search.services.tools import BASE_SKILL
from tests.search import test_agent as fixtures


class ChatTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.BusinessTests.asyncSetUp
    asyncTearDown=fixtures.BusinessTests.asyncTearDown

    async def create(self):
        response=await self.client.post('/api/legal/conversations',json={});self.assertEqual(response.status_code,200);return response.json()['id']
    async def send(self,cid,message,request_id=None):
        return await self.client.post('/api/legal/chat',json={'conversationId':cid,'message':message,'requestId':request_id or str(uuid4())})
    async def use_scoped_skill(self):
        state=(await self.client.get('/api/legal/state')).json();head=self.repository.head()
        skill={**BASE_SKILL,'id':'legal-skill-chat-test','parentId':head['id'],'model':state['model'],'runtimeVersion':state['runtimeVersion'],
               'steps':[{'tool':'search_documents','bindConstraints':True,'limit':2},{'tool':'open_documents'},{'tool':'compose_summary'}]}
        # Seed a previously stored skill; runtime RSI publication has been removed.
        with closing(self.repository.connect()) as db, db:
            db.execute('INSERT INTO skills VALUES (?,?)',(skill['id'],json.dumps(skill)))
            db.execute('UPDATE head SET skill_id=?,revision=revision+1 WHERE id=1',(skill['id'],))

    async def test_free_question_and_followup_use_real_context_and_current_skill(self):
        await self.use_scoped_skill();cid=await self.create()
        first=await self.send(cid,'帮我检索纽约州2024年之后的合同交付资料，附引用。')
        self.assertEqual(first.status_code,200,first.text);value=first.json()
        self.assertEqual(value['result']['task']['jurisdiction'],'纽约州');self.assertEqual(value['result']['calls'],2)
        self.assertEqual(value['result']['sources'][0]['jurisdiction'],'纽约州')
        self.assertEqual(value['result']['trace'][-1]['input']['messages'],self.provider.calls[-1])
        second=await self.send(cid,'把刚才的内容再简短一点。')
        self.assertEqual(second.status_code,200,second.text);reply=second.json()['result']
        self.assertEqual(reply['previousRequestId'],value['result']['id'])
        self.assertEqual(reply['task']['jurisdiction'],'纽约州');self.assertEqual(reply['task']['yearFrom'],2024)
        planner=json.loads(reply['trace'][0]['input']['messages'][-1]['content'])
        self.assertEqual(planner['history'][0]['content'],'帮我检索纽约州2024年之后的合同交付资料，附引用。')
        self.assertEqual(len(second.json()['conversation']['messages']),4)
        self.assertEqual(len(Repository(self.repository.path).conversation(cid)['messages']),4)
        self.assertEqual(len(self.provider.calls),4)

    async def test_html_attachment_preserves_search_context_and_conversation(self):
        await self.use_scoped_skill();cid=await self.create()
        first=await self.send(cid,'帮我检索纽约州2024年之后的合同交付资料，附引用。')
        self.assertEqual(first.status_code,200,first.text)
        self.repository.attach_citation(cid,'citation-test','sample.html','识别文件引用')
        self.repository.sync_citation(cid,'citation-test','识别完成，共 2 条候选。')
        second=await self.send(cid,'把刚才的检索内容再简短一点。')
        self.assertEqual(second.status_code,200,second.text)
        self.assertEqual(second.json()['result']['previousRequestId'],first.json()['result']['id'])
        self.assertEqual(second.json()['result']['task']['jurisdiction'],'纽约州')
        messages=second.json()['conversation']['messages']
        self.assertEqual(len(messages),6)
        self.assertEqual(messages[2]['citationDocumentId'],'citation-test')
        self.assertEqual(messages[3]['content'],'识别完成，共 2 条候选。')

    async def test_other_conversation_does_not_inherit_previous_scope(self):
        first=await self.create();await self.send(first,'纽约州2024年以后的合同交付资料。')
        second=await self.create();result=(await self.send(second,'把刚才的内容简短一点。')).json()['result']
        self.assertEqual(result['kind'],'reply');self.assertEqual(result['sources'],[])
        self.assertIn('哪个地区',result['text']);self.assertEqual(result['calls'],1)

    async def test_greeting_and_clarification_are_not_fabricated_searches(self):
        cid=await self.create();value=(await self.send(cid,'你好')).json()
        self.assertEqual(value['result']['kind'],'reply');self.assertEqual(value['result']['calls'],1)
        self.assertEqual(value['result']['sources'],[]);self.assertTrue(value['result']['evaluation']['notApplicable'])
        self.assertEqual([s['kind'] for s in value['result']['trace']],['understand_question'])

    async def test_duplicate_request_does_not_call_model_twice(self):
        cid=await self.create();rid=str(uuid4())
        first=await self.send(cid,'纽约州2024年以后合同交付资料。',rid);count=len(self.provider.calls)
        again=await self.send(cid,'纽约州2024年以后合同交付资料。',rid)
        self.assertTrue(again.json()['cached']);self.assertEqual(len(self.provider.calls),count)
        self.assertEqual(first.json()['result'],again.json()['result'])
        self.assertEqual((await self.send(cid,'另一个问题',rid)).status_code,409)

    async def test_legacy_searches_migrate_idempotently_and_request_links_work(self):
        old=(await self.client.post('/api/legal/search',json={'taskId':'ny-delivery'})).json()
        for _ in range(2):
            state=(await self.client.get('/api/legal/state')).json();self.assertEqual(len(state['conversations']),1)
        response=await self.client.get('/api/legal/chat/requests/'+old['id'])
        self.assertEqual(response.status_code,200);self.assertEqual(len(response.json()['messages']),2)
        self.assertEqual(response.json()['messages'][1]['content'],old['text'])
        self.assertEqual(len(self.provider.calls),1)

    async def test_failed_reply_is_persisted_with_partial_monitoring_evidence(self):
        cid=await self.create()
        async def bad(_messages):return '{"mode":"invalid"}'
        self.provider.complete=bad
        response=await self.send(cid,'纽约州的合同资料')
        self.assertEqual(response.status_code,502)
        chat=self.repository.conversation(cid);self.assertEqual(chat['messages'][-1]['status'],'failed')
        pending=recorded_executions(self.repository);self.assertEqual(len(pending),1)
        self.assertEqual(pending[0]['traceCoverage'],'partial');self.assertFalse(pending[0]['evaluation']['passed'])

    async def test_restart_marks_incomplete_turn_failed_without_model_retry(self):
        cid=await self.create();self.repository.begin_turn(cid,'尚未完成的问题',str(uuid4()))
        self.repository.interrupt_chat_turns()
        self.assertEqual(self.repository.conversation(cid)['messages'][-1]['status'],'failed')
        self.assertEqual(self.provider.calls,[])

    async def test_router_cannot_bypass_retrieval_by_citing_previous_answer(self):
        cid=await self.create()
        async def bad(_messages):return json.dumps({'mode':'reply','content':'旧资料的结论 [DEMO-DELIVERY-3]'})
        self.provider.complete=bad
        response=await self.send(cid,'把刚才的内容再简短一点。')
        self.assertEqual(response.status_code,502)
        self.assertEqual(self.repository.conversation(cid)['messages'][-1]['status'],'failed')
        self.assertFalse(recorded_executions(self.repository)[0]['evaluation']['passed'])

    async def test_summary_failure_keeps_the_actual_model_attempt(self):
        cid=await self.create();complete=self.provider.complete
        async def bad(messages):
            if '意图路由器' in messages[0]['content']:return await complete(messages)
            return 'invalid summary'
        self.provider.complete=bad
        response=await self.send(cid,'纽约州2024年以后合同交付资料。')
        self.assertEqual(response.status_code,502)
        record=recorded_executions(self.repository)[0]
        self.assertEqual(record['calls'],2)
        self.assertEqual(record['traceCoverage'],'partial')
        self.assertEqual(record['trace'][-2]['output']['raw'],'invalid summary')

    async def test_empty_retrieval_and_readonly_request_do_not_add_summary_calls(self):
        await self.use_scoped_skill();cid=await self.create()
        value=(await self.send(cid,'只检索马萨诸塞州2025年以后的合同付款资料。')).json()
        self.assertEqual(value['result']['calls'],1);self.assertEqual(value['result']['sources'],[])
        count=len(self.provider.calls)
        self.assertEqual((await self.client.get('/api/legal/chat/requests/'+value['result']['id'])).status_code,200)
        self.assertEqual(len(self.provider.calls),count)

    async def test_invalid_message_does_not_create_partial_turn(self):
        cid=await self.create()
        self.assertEqual((await self.send(cid,'')).status_code,400)
        self.assertEqual((await self.send(cid,'x'*6001)).status_code,400)
        self.assertEqual(self.repository.conversation(cid)['messages'],[])
