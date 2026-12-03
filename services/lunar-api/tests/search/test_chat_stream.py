from tests.search import recorded_executions
import asyncio
import json
import unittest
from uuid import uuid4

from lunar_api.search.api.chat_stream import chat_response
from lunar_api.search.services.agent import SearchAgent
from lunar_api.search.services.chat import ChatAgent
from lunar_api.search.services.projection import AnswerProjection
from lunar_api.search.services.tools import BASE_SKILL
from tests.search import test_agent as fixtures


class ProjectionTests(unittest.TestCase):
    def test_byte_sized_json_fragments_and_escapes(self):
        raw=json.dumps({'conclusion':'中文 "引号"\n换行 🧠','points':[{'citationIds':['DEMO-1'],'text':'第一点'},{'text':'第二点','citationIds':[]}],'limitations':'演示资料'})
        projection=AnswerProjection('summary')
        self.assertEqual(''.join(projection.feed(c) for c in raw),'中文 "引号"\n换行 🧠\n\n- 第一点\n\n- 第二点\n\n资料限制：演示资料')

    def test_reply_and_routing_fields(self):
        projection=AnswerProjection('reply')
        self.assertEqual(projection.feed('{"mode":"search","topic":"合同 付款"}'),'')
        projection=AnswerProjection('reply')
        self.assertEqual(projection.feed('```json\n{"content":"你好","mode":"reply"}\n```'),'你好')


class StreamTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.BusinessTests.asyncSetUp
    asyncTearDown=fixtures.BusinessTests.asyncTearDown

    def worker(self):
        return ChatAgent(SearchAgent(),self.repository,self.provider,lambda:{'model':'test'},'test','test')

    async def enable_stream(self):
        async def stream(messages):
            raw=await self.provider.complete(messages)
            for char in raw:
                yield char
        self.provider.stream=stream

    async def test_sse_endpoint_search_validation_and_cached_retry(self):
        await self.enable_stream()
        cid=self.repository.create_conversation()['id'];rid=str(uuid4())
        payload={'conversationId':cid,'requestId':rid,'message':'纽约州2024年以后的合同交付资料。'}
        response=await self.client.post('/api/legal/chat',json=payload,headers={'Accept':'text/event-stream'})
        self.assertEqual(response.status_code,200)
        self.assertIn('text/event-stream',response.headers['content-type'])
        events=[(part.split('\n')[0][7:],json.loads(part.split('\ndata: ')[1])) for part in response.text.strip().split('\n\n')]
        text=''.join(value['text'] for kind,value in events if kind=='delta')
        self.assertIn('根据实际取回',text);self.assertNotIn('citationIds',text)
        final=events[-1][1];self.assertEqual(events[-1][0],'done')
        self.assertTrue(final['result']['sources']);self.assertEqual(final['conversation']['messages'][-1]['status'],'complete')
        self.assertEqual(len(self.provider.calls),2)
        again=await self.client.post('/api/legal/chat',json=payload,headers={'Accept':'text/event-stream'})
        self.assertIn('"cached": true',again.text);self.assertEqual(len(self.provider.calls),2)

    async def test_delta_arrives_before_model_finishes_and_disconnect_cancels(self):
        gate=asyncio.Event();closed=asyncio.Event()
        async def stream(_messages):
            try:
                yield '{"mode":"reply","content":"正在生成'
                await gate.wait()
                yield '完成"}'
            finally:closed.set()
        self.provider.stream=stream
        cid=self.repository.create_conversation()['id'];lock=asyncio.Lock()
        response=await chat_response(self.worker(),lock,cid,'你好',str(uuid4()),BASE_SKILL)
        iterator=response.body_iterator
        for _ in range(10):
            chunk=await asyncio.wait_for(anext(iterator),1)
            if 'event: delta' in chunk:
                self.assertIn('正在生成',chunk);break
        else:self.fail('No incremental answer delivered')
        self.assertFalse(gate.is_set());self.assertTrue(lock.locked())
        await iterator.aclose()
        self.assertTrue(closed.is_set());self.assertFalse(lock.locked())
        self.assertEqual(self.repository.conversation(cid)['messages'][-1]['status'],'failed')
        self.assertIn('正在生成',recorded_executions(self.repository)[0]['trace'][0]['output']['raw'])

    async def test_invalid_final_output_is_error_and_does_not_save_preview(self):
        async def stream(_messages):
            yield '{"mode":"reply","content":"未校验预览'
        self.provider.stream=stream
        cid=self.repository.create_conversation()['id']
        response=await self.client.post('/api/legal/chat',json={'conversationId':cid,'requestId':str(uuid4()),'message':'你好'},headers={'Accept':'text/event-stream'})
        self.assertIn('event: delta',response.text);self.assertIn('event: error',response.text);self.assertNotIn('event: done',response.text)
        chat=self.repository.conversation(cid)
        self.assertEqual(chat['messages'][-1]['status'],'failed');self.assertNotEqual(chat['messages'][-1]['content'],'未校验预览')
        # An error must release the service lock for the next request.
        self.provider.stream=lambda messages: self.good_reply()
        result=await self.client.post('/api/legal/chat',json={'conversationId':cid,'requestId':str(uuid4()),'message':'你好'},headers={'Accept':'text/event-stream'})
        self.assertIn('event: done',result.text)

    async def good_reply(self):
        yield '{"mode":"reply","content":"你好"}'
