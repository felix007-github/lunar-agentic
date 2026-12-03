from contextlib import closing
import asyncio
import threading
import time
import unittest
from uuid import uuid4

from lunar_api.search.storage.repository import Repository
from tests.search import test_agent as fixtures


class ConversationManagementTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.BusinessTests.asyncSetUp
    asyncTearDown = fixtures.BusinessTests.asyncTearDown

    async def create(self):
        return (await self.client.post('/api/legal/conversations', json={})).json()['id']

    async def test_rename_persists_without_changing_messages_or_calling_model(self):
        cid = await self.create()
        self.repository.attach_citation(cid, 'html-1', 'sample.html')
        before = self.repository.conversation(cid)
        response = await self.client.patch('/api/legal/conversations/' + cid, json={'title': '  引用核对  '})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['title'], '引用核对')
        self.assertEqual(response.json()['messages'], before['messages'])
        self.assertEqual(Repository(self.repository.path).conversation(cid)['title'], '引用核对')
        self.assertEqual(self.provider.calls, [])

    async def test_explicit_default_title_is_not_overwritten_by_first_message_or_upload(self):
        for upload in (True, False):
            cid = await self.create()
            await self.client.patch('/api/legal/conversations/' + cid, json={'title': '新的对话'})
            if upload:
                self.repository.attach_citation(cid, 'html-' + cid, 'sample.html')
            else:
                self.repository.begin_turn(cid, '你好', str(uuid4()))
            self.assertEqual(self.repository.conversation(cid)['title'], '新的对话')

    async def test_invalid_titles_missing_conversations_and_busy_service(self):
        cid = await self.create()
        for title in (None, '', '  ', 'x' * 101, 123, []):
            response = await self.client.patch('/api/legal/conversations/' + cid, json={'title': title})
            self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(self.repository.conversation(cid)['title'], '新的对话')
        self.assertEqual((await self.client.patch('/api/legal/conversations/missing', json={'title': 'test'})).status_code, 404)
        self.assertEqual((await self.client.delete('/api/legal/conversations/missing')).status_code, 404)
        async with self.app.state.search.locks.hold(cid):
            self.assertEqual((await self.client.patch('/api/legal/conversations/' + cid, json={'title': 'test'})).status_code, 409)
            self.assertEqual((await self.client.delete('/api/legal/conversations/' + cid)).status_code, 409)
        self.assertEqual(self.repository.conversation(cid)['title'], '新的对话')

    async def test_delete_cleans_turns_and_results_without_recreating_history(self):
        cid, other = await self.create(), await self.create()
        response = await self.client.post('/api/legal/chat', json={'conversationId': cid, 'message': '你好', 'requestId': str(uuid4())})
        self.assertEqual(response.status_code, 200, response.text)
        rid = response.json()['result']['id']
        calls = len(self.provider.calls)
        deleted = await self.client.delete('/api/legal/conversations/' + cid)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        for _ in range(2):
            self.assertEqual([chat['id'] for chat in Repository(self.repository.path).conversations()], [other])
        self.assertEqual((await self.client.get('/api/legal/conversations/' + cid)).status_code, 404)
        self.assertEqual((await self.client.get('/api/legal/chat/requests/' + rid)).status_code, 404)
        self.assertEqual((await self.client.get('/api/legal/searches/' + rid)).status_code, 404)
        with closing(self.repository.connect()) as db:
            for table in ('chat_turns', 'chat_runs'):
                self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table} WHERE conversation_id=?', (cid,)).fetchone()[0], 0)
        self.assertEqual(len(self.provider.calls), calls)

    async def test_unfinished_reply_cannot_be_deleted_but_failed_reply_can(self):
        cid = await self.create()
        self.repository.begin_turn(cid, '尚未完成', str(uuid4()))
        self.assertEqual((await self.client.delete('/api/legal/conversations/' + cid)).status_code, 409)
        self.repository.interrupt_chat_turns()
        self.assertEqual((await self.client.delete('/api/legal/conversations/' + cid)).status_code, 200)

    async def test_generating_one_conversation_does_not_block_another(self):
        first, second, disposable = await self.create(), await self.create(), await self.create()
        entered, release = asyncio.Event(), asyncio.Event()
        original = self.provider.complete

        async def blocked(messages):
            if '你好' in messages[-1]['content']:
                entered.set()
                await release.wait()
            return await original(messages)

        self.provider.complete = blocked
        pending = asyncio.create_task(self.client.post('/api/legal/chat', json={
            'conversationId': first, 'message': '你好', 'requestId': str(uuid4()),
        }))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            conflict = await self.client.patch('/api/legal/conversations/' + first, json={'title': 'busy'})
            self.assertEqual(conflict.status_code, 409)
            renamed = await asyncio.wait_for(self.client.patch('/api/legal/conversations/' + second, json={'title': '可独立操作'}), 2)
            self.assertEqual(renamed.status_code, 200, renamed.text)
            self.assertEqual((await self.client.delete('/api/legal/conversations/' + disposable)).status_code, 200)
            other = await asyncio.wait_for(self.client.post('/api/legal/chat', json={
                'conversationId': second, 'message': '您好', 'requestId': str(uuid4()),
            }), 5)
            self.assertEqual(other.status_code, 200, other.text)
            self.assertFalse(pending.done())
        finally:
            release.set()
            result = await pending
        self.assertEqual(result.status_code, 200, result.text)

    async def test_sqlite_lock_wait_does_not_block_unrelated_http(self):
        cid = await self.create()
        entered = threading.Event()
        rename = self.repository.rename_conversation

        def waiting(*args):
            entered.set()
            return rename(*args)

        self.repository.rename_conversation = waiting
        blocker = self.repository.connect()
        blocker.execute('BEGIN IMMEDIATE')
        started = time.monotonic()
        pending = asyncio.create_task(self.client.patch('/api/legal/conversations/' + cid, json={'title': '等待数据库'}))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            response = await asyncio.wait_for(self.client.get('/openapi.json'), 2)
            self.assertEqual(response.status_code, 200)
            self.assertLess(time.monotonic() - started, 2)
            self.assertFalse(pending.done())
        finally:
            blocker.rollback()
            blocker.close()
            result = await pending
        self.assertEqual(result.status_code, 200, result.text)

    async def test_cancellation_during_initial_write_does_not_leave_a_pending_reply(self):
        cid, rid = await self.create(), str(uuid4())
        written, release = threading.Event(), threading.Event()
        begin = self.repository.begin_turn

        def paused(*args, **kwargs):
            result = begin(*args, **kwargs)
            written.set()
            assert release.wait(3)
            return result

        self.repository.begin_turn = paused
        pending = asyncio.create_task(self.client.post('/api/legal/chat', json={
            'conversationId': cid, 'message': '你好', 'requestId': rid,
        }))
        try:
            self.assertTrue(await asyncio.to_thread(written.wait, 3))
            pending.cancel()
            await asyncio.sleep(0)
            self.assertTrue(self.app.state.search.locks.locked(cid))
        finally:
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        self.assertEqual(self.repository.conversation(cid)['messages'][-1]['status'], 'failed')
        self.assertFalse(self.app.state.search.locks.locked(cid))
        self.assertEqual(self.provider.calls, [])

    async def test_cancellation_after_commit_keeps_the_completed_result(self):
        cid, rid = await self.create(), str(uuid4())
        written, release = threading.Event(), threading.Event()
        finish = self.repository.finish_turn

        def paused(*args, **kwargs):
            result = finish(*args, **kwargs)
            written.set()
            assert release.wait(3)
            return result

        self.repository.finish_turn = paused
        pending = asyncio.create_task(self.client.post('/api/legal/chat', json={
            'conversationId': cid, 'message': '你好', 'requestId': rid,
        }))
        try:
            self.assertTrue(await asyncio.to_thread(written.wait, 3))
            pending.cancel()
            await asyncio.sleep(0)
            self.assertTrue(self.app.state.search.locks.locked(cid))
        finally:
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await pending
        self.assertEqual(self.repository.conversation(cid)['messages'][-1]['status'], 'complete')
        self.assertEqual(self.repository.execution(rid)['kind'], 'reply')
        self.assertFalse(self.app.state.search.locks.locked(cid))

    async def test_parallel_searches_keep_their_conversation_scope_separate(self):
        first, second = await self.create(), await self.create()
        two_started, release = asyncio.Event(), asyncio.Event()
        original, started = self.provider.complete, 0

        async def simultaneous(messages):
            nonlocal started
            if '意图路由器' in messages[0]['content']:
                started += 1
                if started == 2:
                    two_started.set()
                await release.wait()
            return await original(messages)

        self.provider.complete = simultaneous
        pending = [asyncio.create_task(self.client.post('/api/legal/chat', json={
            'conversationId': cid, 'message': message, 'requestId': str(uuid4()),
        })) for cid, message in ((first, '纽约州2024年以后的合同交付资料。'), (second, '加州2022年以后的合同交付资料。'))]
        try:
            await asyncio.wait_for(two_started.wait(), 5)
        finally:
            release.set()
            responses = await asyncio.wait_for(asyncio.gather(*pending), 20)
        for response, cid, jurisdiction in zip(responses, (first, second), ('纽约州', '加州')):
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['conversation']['id'], cid)
            self.assertEqual(response.json()['result']['task']['jurisdiction'], jurisdiction)
            self.assertEqual(len(self.repository.conversation(cid)['messages']), 2)

    async def test_cancelling_resume_during_claim_restores_interrupted_state(self):
        from unittest.mock import patch
        from tests.search import test_run_storage as storage
        from lunar_api.search.services.agent import SearchAgent
        from lunar_api.search.services.chat import ChatAgent

        cid, rid, snapshot = storage.RunStorageTests.prepare(self)
        self.repository.interrupt_run(rid, '暂停的执行')
        claimed, release = threading.Event(), threading.Event()
        original = self.repository.claim_run

        def paused(*args):
            result = original(*args)
            claimed.set()
            assert release.wait(3)
            return result

        self.repository.claim_run = paused
        worker = ChatAgent(SearchAgent(), self.repository, self.provider, lambda: snapshot['model'],
                           snapshot['suiteVersion'], snapshot['runtimeVersion'])

        async def resumable(_identifier):
            return {'resumable': True}

        worker.recovery.status = resumable
        with patch('lunar_api.search.services.chat.GRAPH_VERSION', snapshot['graphVersion']):
            pending = asyncio.create_task(worker.resume(rid))
            try:
                self.assertTrue(await asyncio.to_thread(claimed.wait, 3))
                pending.cancel()
                await asyncio.sleep(0)
            finally:
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await pending
        self.assertEqual(self.repository.run(rid)['status'], 'interrupted')
        self.assertEqual(self.repository.conversation(cid)['messages'][-1]['status'], 'interrupted')
        self.assertEqual(self.provider.calls, [])
