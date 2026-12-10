from tests.search import recorded_executions
import asyncio
import json
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx

from lunar_api.search.app import create_app
from lunar_api.search.infrastructure.tools_client import ToolsClient
from lunar_api.search.services.agent import SearchAgent
from lunar_api.search.services.chat import context_for, plan_messages
from lunar_api.search.services.tools import LegalTools, task_for
from lunar_api.search.storage.repository import now
from tests.database import Repository
from tests.search import test_agent as fixtures


class ChatRecoveryTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.BusinessTests.asyncSetUp
    asyncTearDown = fixtures.BusinessTests.asyncTearDown

    async def prepare(self, *, seed_history=False, changes=None):
        state = (await self.client.get('/api/legal/state')).json()
        chat_id = self.repository.create_conversation()['id']
        previous = None
        if seed_history:
            previous = str(uuid4())
            response = await self.client.post('/api/legal/chat', json={
                'conversationId': chat_id, 'requestId': previous, 'message': '你好',
            })
            self.assertEqual(response.status_code, 200, response.text)
        request_id = str(uuid4())
        task = {**task_for('ny-delivery'), 'id': 'chat:' + request_id}
        chat, _ = self.repository.begin_turn(chat_id, task['question'], request_id)
        history = context_for(chat)
        messages = plan_messages(task['question'], history)
        plan = {'mode': 'search', **{key: task[key] for key in ('jurisdiction', 'yearFrom', 'topic')}}
        raw = json.dumps(plan, ensure_ascii=False)
        skill = {key: value for key, value in state['currentSkill'].items() if key != 'markdown'}
        snapshot = {
            'task': task, 'skill': skill, 'history': history,
            'trace': [{'id': 'understand', 'kind': 'understand_question', 'name': '理解问题与对话上下文',
                       'status': 'success', 'durationMs': 0, 'input': {'messages': messages},
                       'output': {'raw': raw, 'plan': plan}}],
            'messages': messages, 'raw': raw, 'previousRequestId': previous,
            'calls': 1, 'createdAt': now(), 'model': state['model'],
            'runtimeVersion': state['runtimeVersion'], 'suiteVersion': state['suiteVersion'],
            'localRuntimeVersion': state['localRuntimeVersion'], 'catalogFingerprint': state['catalogFingerprint'],
            'manifest': await ToolsClient().manifest(),
            'graphVersion': state['execution']['graph'], 'requestId': request_id, 'conversationId': chat_id,
        }
        snapshot.update(changes or {})
        self.repository.prepare_run(chat_id, request_id, snapshot)
        return chat_id, request_id, snapshot

    async def run_status(self, request_id):
        response = await self.client.get(f'/api/legal/chat/requests/{request_id}/run')
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def reopen(self):
        await self.client.aclose()
        self.repository = Repository(self.repository.path)
        self.repository.interrupt_chat_turns()
        self.app = create_app(self.repository, self.provider)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                       base_url='http://127.0.0.1:4321',
                                       headers={'Origin': 'http://127.0.0.1:5100'})

    async def test_prepared_resume_uses_frozen_understanding_history_and_public_run_view(self):
        chat_id, request_id, snapshot = await self.prepare(seed_history=True)
        calls_before = len(self.provider.calls)
        pending_before = len(recorded_executions(self.repository))
        await self.reopen()
        before = await self.run_status(request_id)
        self.assertTrue(before['resumable'])
        self.assertEqual(before['status'], 'interrupted')
        self.assertEqual(before['completedSteps'], ['understand_question'])
        for private in ('snapshot', 'history', 'messages', 'raw', 'model'):
            self.assertNotIn(private, before)
        response = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()['result']
        self.assertEqual(len(self.provider.calls), calls_before + 1)
        self.assertNotIn('意图路由器', self.provider.calls[-1][0]['content'])
        self.assertEqual(result['task'], snapshot['task'])
        self.assertEqual(result['previousRequestId'], snapshot['previousRequestId'])
        self.assertEqual(result['messages'][2:-1], snapshot['history'])
        self.assertEqual(result['createdAt'], snapshot['createdAt'])
        self.assertEqual(result['id'], request_id)
        self.assertEqual(result['calls'], 2)
        self.assertEqual(len(recorded_executions(self.repository)), pending_before + 1)
        conversation = (await self.client.get(f'/api/legal/conversations/{chat_id}')).json()
        self.assertEqual(conversation, response.json()['conversation'])
        self.assertEqual(len(conversation['messages']), 4)
        self.assertEqual(conversation['messages'][-1]['run']['status'], 'complete')
        self.assertFalse(conversation['messages'][-1]['run']['resumable'])

    async def test_tool_checkpoint_resume_skips_committed_tools_and_counts_new_model_attempt(self):
        _, request_id, snapshot = await self.prepare()
        agent = SearchAgent(self.app.state.search.agent.checkpoint_path)

        async def interrupted_summary(_messages):
            self.repository.record_run_call(request_id)
            raise RuntimeError('simulated interruption before a completed model answer')

        with self.assertRaisesRegex(RuntimeError, 'simulated interruption'):
            await agent.execute(snapshot['task'], snapshot['skill'], interrupted_summary, run_id=request_id)
        await self.reopen()
        status = await self.run_status(request_id)
        self.assertTrue(status['resumable'])
        self.assertEqual(status['completedSteps'], ['understand_question', 'search_documents', 'open_documents'])
        self.assertEqual(status['nextSteps'], ['compose_summary'])
        with patch.object(LegalTools, 'execute_step', side_effect=AssertionError('Committed tools must not repeat')):
            response = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()['result']
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(result['calls'], 3)
        self.assertEqual([step['kind'] for step in result['trace']], [
            'understand_question', 'search_documents', 'open_documents', 'compose_summary',
        ])

    async def test_finish_failure_recovers_complete_checkpoint_and_retries_are_idempotent(self):
        chat_id = self.repository.create_conversation()['id']
        request_id = str(uuid4())
        payload = {'conversationId': chat_id, 'requestId': request_id,
                   'message': '纽约州2024年以后的合同交付资料。'}
        with patch.object(self.repository, 'finish_turn', side_effect=OSError('simulated commit failure')):
            failed_commit = await self.client.post('/api/legal/chat', json=payload)
        self.assertEqual(failed_commit.status_code, 503, failed_commit.text)
        self.assertEqual(len(self.provider.calls), 2)
        prepared = self.repository.run(request_id)['snapshot']
        self.assertEqual(self.repository.run(request_id)['status'], 'interrupted')
        self.assertEqual(recorded_executions(self.repository), [])
        self.assertEqual((await self.client.get(f'/api/legal/searches/{request_id}')).status_code, 404)
        await self.reopen()
        self.assertTrue((await self.run_status(request_id))['resumable'])
        with (
            patch.object(LegalTools, 'execute_step', side_effect=AssertionError('Do not rerun finished tools')),
            patch.object(self.provider, 'complete', side_effect=AssertionError('Do not regenerate a completed answer')) as model,
        ):
            response = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})
            self.assertEqual(response.status_code, 200, response.text)
            first = response.json()
            self.assertFalse(first['cached'])
            self.assertEqual(first['result']['id'], request_id)
            self.assertEqual(first['result']['createdAt'], prepared['createdAt'])
            self.assertEqual(first['result']['calls'], 2)
            self.assertEqual(len(first['conversation']['messages']), 2)
            again = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})
            self.assertEqual(again.status_code, 200, again.text)
            self.assertTrue(again.json()['cached'])
            self.assertEqual(again.json()['result'], first['result'])
            retry = await self.client.post('/api/legal/chat', json=payload)
            self.assertEqual(retry.status_code, 200, retry.text)
            self.assertTrue(retry.json()['cached'])
            model.assert_not_called()
        self.assertEqual(len(recorded_executions(self.repository)), 1)
        self.assertEqual(self.repository.execution(request_id), first['result'])

    async def test_changed_versions_and_later_conversation_prevent_resume_without_model_calls(self):
        for key in ('model', 'runtimeVersion', 'suiteVersion', 'graphVersion'):
            with self.subTest(key=key):
                changed = {'model': 'another-model'} if key == 'model' else 'another-version'
                _, request_id, _ = await self.prepare(changes={key: changed})
                self.repository.interrupt_chat_turns()
                status = await self.run_status(request_id)
                self.assertFalse(status['resumable'])
                self.assertTrue(status['reason'])
                response = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})
                self.assertEqual(response.status_code, 409, response.text)
                streamed = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={},
                                                 headers={'Accept': 'text/event-stream'})
                self.assertEqual(streamed.status_code, 409, streamed.text)
                self.assertIn('application/json', streamed.headers['content-type'])
        chat_id, request_id, _ = await self.prepare()
        self.repository.interrupt_chat_turns()
        self.repository.begin_turn(chat_id, '后续的新问题。', str(uuid4()))
        self.assertFalse((await self.run_status(request_id))['resumable'])
        response = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.provider.calls, [])

    async def test_resume_rejects_replacement_inputs_and_untrusted_origin(self):
        _, request_id, _ = await self.prepare()
        self.repository.interrupt_chat_turns()
        path = f'/api/legal/chat/requests/{request_id}/resume'
        for body in ({'message': '替换原问题。'}, {'skill': {}}, {'conversationId': str(uuid4())}):
            with self.subTest(body=body):
                response = await self.client.post(path, json=body)
                self.assertEqual(response.status_code, 400, response.text)
        denied = await self.client.post(path, json={}, headers={'Origin': 'http://127.0.0.1:9999'})
        self.assertEqual(denied.status_code, 403)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                    base_url='http://127.0.0.1:4321') as no_origin:
            denied = await no_origin.post(path, json={})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual((await self.run_status(request_id))['status'], 'interrupted')
        self.assertEqual(self.provider.calls, [])

    async def test_resume_sse_emits_done_with_original_request_and_public_run(self):
        _, request_id, _ = await self.prepare()
        self.repository.interrupt_chat_turns()
        response = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={},
                                          headers={'Accept': 'text/event-stream'})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn('text/event-stream', response.headers['content-type'])
        events = [(part.split('\n')[0][7:], json.loads(part.split('\ndata: ')[1]))
                  for part in response.text.strip().split('\n\n')]
        self.assertEqual(events[-1][0], 'done')
        done = events[-1][1]
        self.assertEqual(done['result']['id'], request_id)
        self.assertEqual(done['conversation']['messages'][-1]['run']['status'], 'complete')
        self.assertEqual(len(self.provider.calls), 1)

    async def test_ordinary_model_failure_is_terminal_and_cannot_resume(self):
        complete = self.provider.complete

        async def invalid_summary(messages):
            if '意图路由器' in messages[0]['content']:
                return await complete(messages)
            return 'invalid summary'

        self.provider.complete = invalid_summary
        chat_id = self.repository.create_conversation()['id']
        request_id = str(uuid4())
        response = await self.client.post('/api/legal/chat', json={
            'conversationId': chat_id, 'requestId': request_id,
            'message': '纽约州2024年以后的合同交付资料。',
        })
        self.assertEqual(response.status_code, 502, response.text)
        calls_before = len(self.provider.calls)
        status = await self.run_status(request_id)
        self.assertEqual(status['status'], 'failed')
        self.assertFalse(status['resumable'])
        self.assertEqual((await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})).status_code, 409)
        self.assertEqual(len(self.provider.calls), calls_before)
        self.assertEqual(len(recorded_executions(self.repository)), 1)

    async def test_http_disconnect_cancels_search_instead_of_making_it_resumable(self):
        closed = asyncio.Event()
        blocked = asyncio.Event()
        disconnected = asyncio.Event()

        async def stream(messages):
            if '意图路由器' in messages[0]['content']:
                yield await self.provider.complete(messages)
                return
            try:
                yield '{"conclusion":"即将断开连接'
                await blocked.wait()
                yield '完成","points":[],"limitations":"演示资料"}'
            finally:
                closed.set()

        self.provider.stream = stream
        chat_id = self.repository.create_conversation()['id']
        request_id = str(uuid4())
        payload = json.dumps({'conversationId': chat_id, 'requestId': request_id,
                              'message': '纽约州2024年以后的合同交付资料。'}).encode()
        received_request = False
        bodies = []

        async def receive():
            nonlocal received_request
            if not received_request:
                received_request = True
                return {'type': 'http.request', 'body': payload, 'more_body': False}
            await disconnected.wait()
            return {'type': 'http.disconnect'}

        async def send(message):
            if message['type'] == 'http.response.body':
                bodies.append(message.get('body', b''))
                if b'event: delta' in bodies[-1]:
                    disconnected.set()

        scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.0'},
                 'http_version': '1.1', 'method': 'POST', 'scheme': 'http',
                 'path': '/api/legal/chat', 'raw_path': b'/api/legal/chat', 'query_string': b'',
                 'root_path': '', 'server': ('127.0.0.1', 4321), 'client': ('127.0.0.1', 12345),
                 'headers': [(b'host', b'127.0.0.1:4321'), (b'origin', b'http://127.0.0.1:5100'),
                             (b'content-type', b'application/json'), (b'accept', b'text/event-stream')]}
        await asyncio.wait_for(self.app(scope, receive, send), 5)
        self.assertTrue(disconnected.is_set())
        self.assertTrue(closed.is_set())
        self.assertIn('即将断开连接', b''.join(bodies).decode())
        status = await self.run_status(request_id)
        self.assertEqual(status['status'], 'cancelled')
        self.assertFalse(status['resumable'])
        response = await self.client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(self.repository.conversation(chat_id)['messages'][-1]['status'], 'failed')
        self.assertEqual(len(recorded_executions(self.repository)), 1)
