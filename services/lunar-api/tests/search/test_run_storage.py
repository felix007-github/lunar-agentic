from tests.search import recorded_executions
import copy
import json
import shutil
import psycopg
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from lunar_api.common.errors import ServiceError
from lunar_api.common.execution_log import LOGGER_NAME
from lunar_api.search.services.tools import BASE_SKILL, task_for
from lunar_api.search.storage.repository import now
from tests.database import Repository


class RunStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1] / '.cache' / 'tests'
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)
        self.repository = Repository(self.directory / 'search-store')

    def tearDown(self):
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    def prepare(self):
        chat = self.repository.create_conversation()
        request_id = str(uuid4())
        task = task_for('ny-delivery')
        self.repository.begin_turn(chat['id'], task['question'], request_id)
        snapshot = {
            'requestId': request_id, 'conversationId': chat['id'],
            'task': task, 'skill': copy.deepcopy(BASE_SKILL), 'history': [],
            'trace': [{'id': 'understand', 'kind': 'understand_question', 'status': 'success'}],
            'messages': [{'role': 'user', 'content': task['question']}],
            'raw': json.dumps({'mode': 'search', 'jurisdiction': '纽约州'}),
            'previousRequestId': None, 'calls': 1, 'createdAt': now(),
            'model': {'model': 'test-model', 'endpointHash': 'test-endpoint'},
            'runtimeVersion': 'runtime-v1', 'suiteVersion': 'suite-v1', 'graphVersion': 'graph-v1',
        }
        self.repository.prepare_run(chat['id'], request_id, snapshot)
        return chat['id'], request_id, snapshot

    def claim(self, repository, request_id, snapshot, **changes):
        versions = {key: snapshot[key] for key in ('model', 'runtimeVersion', 'suiteVersion', 'graphVersion')}
        versions.update(changes)
        return repository.claim_run(request_id, versions['model'], versions['runtimeVersion'],
                                    versions['suiteVersion'], versions['graphVersion'])

    def result(self, request_id, snapshot, failed=False, cancelled=False):
        return {
            'id': request_id, 'conversationId': snapshot['conversationId'],
            'task': snapshot['task'], 'skillId': snapshot['skill']['id'],
            'summary': {'conclusion': '执行失败。' if failed else '已完成。', 'points': [], 'limitations': '合成演示。'},
            'sources': [], 'trace': snapshot['trace'], 'messages': snapshot['messages'],
            'text': '执行失败。' if failed else '已完成。', 'kind': 'error' if failed else 'search',
            'model': snapshot['model'], 'runtimeVersion': snapshot['runtimeVersion'],
            'calls': snapshot['calls'], 'cancelled': cancelled,
        }

    def test_execution_logs_preserve_correlation_through_resume_and_failure(self):
        private = 'private-gateway-response-placeholder'
        with self.assertLogs(LOGGER_NAME, level='INFO') as captured:
            chat_id, request_id, snapshot = self.prepare()
            self.repository.save_run_stage(request_id, {'id': 'open_documents', 'text': private})
            self.repository.record_run_call(request_id)
            self.repository.interrupt_run(request_id, private)
            self.claim(self.repository, request_id, snapshot)
            result = self.result(request_id, snapshot, failed=True)
            result['text'] = private
            result['trace'].append({'kind': 'compose_summary', 'status': 'error',
                                    'durationMs': 22, 'input': {'prompt': private}})
            self.repository.finish_turn(chat_id, result, failed=True)
            self.repository.finish_turn(chat_id, result, failed=True)

        events = [json.loads(record.getMessage()) for record in captured.records]
        self.assertEqual({item['application'] for item in events}, {'legal-search'})
        self.assertEqual({item['requestId'] for item in events}, {request_id})
        self.assertEqual({item['conversationId'] for item in events}, {chat_id})
        self.assertEqual({item['runId'] for item in events[1:]}, {request_id})
        self.assertEqual([item['event'] for item in events], [
            'request.started', 'run.prepared', 'stage.recorded', 'model.started',
            'run.interrupted', 'run.resumed', 'step.finished', 'step.finished', 'request.finished',
        ])
        self.assertEqual(events[4]['step'], 'open_documents')
        self.assertEqual((events[-2]['step'], events[-2]['status'], events[-2]['durationMs']),
                         ('compose_summary', 'failed', 22))
        self.assertEqual((events[-1]['status'], events[-1]['errorCode']), ('failed', 'execution-failed'))
        self.assertNotIn(private, '\n'.join(captured.output))

    def test_restart_preserves_prepared_snapshot_without_emitting_terminal_execution(self):
        chat_id, request_id, snapshot = self.prepare()
        legacy_chat = self.repository.create_conversation()
        legacy_id = str(uuid4())
        self.repository.begin_turn(legacy_chat['id'], '理解尚未保存的问题', legacy_id)
        self.repository.save_run_stage(request_id, {'id': 'open_documents', 'text': '资料原文已读取。'})

        reopened = Repository(self.repository.path)
        reopened.interrupt_chat_turns()
        reopened.interrupt_chat_turns()
        run = reopened.run(request_id)
        self.assertEqual(run['status'], 'interrupted')
        self.assertEqual(run['snapshot'], snapshot)
        self.assertEqual(run['stage']['id'], 'open_documents')
        self.assertTrue(run['reason'])
        self.assertEqual(reopened.conversation(chat_id)['messages'][-1]['status'], 'interrupted')
        self.assertEqual(reopened.conversation(legacy_chat['id'])['messages'][-1]['status'], 'failed')
        self.assertEqual(recorded_executions(reopened), [])
        for identifier in (request_id, legacy_id):
            with self.subTest(identifier=identifier), self.assertRaises(ServiceError) as raised:
                reopened.execution(identifier)
            self.assertEqual(raised.exception.status, 404)
        with self.assertRaises(ServiceError) as raised:
            reopened.run(legacy_id)
        self.assertEqual(raised.exception.status, 404)

    def test_only_one_concurrent_claim_can_resume_the_original_turn(self):
        chat_id, request_id, snapshot = self.prepare()
        self.repository.interrupt_chat_turns()
        repositories = [Repository(self.repository.path), Repository(self.repository.path)]
        barrier = Barrier(2)

        def attempt(repository):
            barrier.wait(timeout=5)
            try:
                return self.claim(repository, request_id, snapshot)
            except ServiceError as error:
                return error.status

        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(attempt, repositories))
        self.assertEqual(sum(isinstance(outcome, dict) for outcome in outcomes), 1)
        self.assertEqual([outcome for outcome in outcomes if isinstance(outcome, int)], [409])
        run = self.repository.run(request_id)
        self.assertEqual(run['status'], 'running')
        self.assertEqual(run['snapshot'], snapshot)
        chat = self.repository.conversation(chat_id)
        self.assertEqual(len(chat['messages']), 2)
        self.assertEqual(chat['messages'][-1]['id'], 'assistant:' + request_id)
        self.assertEqual(chat['messages'][-1]['status'], 'pending')
        self.assertEqual(recorded_executions(self.repository), [])

    def test_changed_versions_and_later_messages_block_resume_without_mutating_run(self):
        chat_id, request_id, snapshot = self.prepare()
        self.repository.interrupt_chat_turns()
        before = self.repository.run(request_id)
        for key in ('model', 'runtimeVersion', 'suiteVersion', 'graphVersion'):
            with self.subTest(key=key):
                changed = {'model': 'other-model'} if key == 'model' else 'other-version'
                with self.assertRaises(ServiceError) as raised:
                    self.claim(self.repository, request_id, snapshot, **{key: changed})
                self.assertEqual(raised.exception.status, 409)
                self.assertEqual(self.repository.run(request_id), before)
        self.repository.begin_turn(chat_id, '后续的新问题', str(uuid4()))
        with self.assertRaises(ServiceError) as raised:
            self.claim(self.repository, request_id, snapshot)
        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(self.repository.run(request_id), before)

    def test_prepared_snapshot_is_frozen_and_cannot_be_replaced(self):
        chat_id, request_id, snapshot = self.prepare()
        expected = copy.deepcopy(snapshot)
        snapshot['history'].append({'role': 'user', 'content': '后来的会话内容。'})
        snapshot['skill']['steps'][0]['bindConstraints'] = True
        snapshot['model']['model'] = 'changed-model'
        self.assertEqual(self.repository.run(request_id)['snapshot'], expected)
        with self.assertRaises(ServiceError) as raised:
            self.repository.prepare_run(chat_id, request_id, snapshot)
        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(self.repository.run(request_id)['snapshot'], expected)

    def test_terminal_commit_is_idempotent_and_conflicting_results_cannot_overwrite_it(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                chat_id, request_id, snapshot = self.prepare()
                result = self.result(request_id, snapshot, failed=failed)
                pending_before = len(recorded_executions(self.repository))
                committed = self.repository.finish_turn(chat_id, result, failed=failed)
                expected = copy.deepcopy(self.repository.execution(request_id))
                reloaded = Repository(self.repository.path)
                retry = copy.deepcopy(expected)
                retry.pop('executionKind')
                self.assertEqual(reloaded.finish_turn(chat_id, retry, failed=failed), committed)
                self.assertEqual(reloaded.finish_turn(chat_id, copy.deepcopy(result), failed=failed), committed)
                self.assertEqual(len(recorded_executions(reloaded)), pending_before + 1)
                self.assertEqual(reloaded.run(request_id)['status'], 'failed' if failed else 'complete')
                for changed, changed_failed in (({**result, 'text': '另一个结果。'}, failed), (result, not failed)):
                    with self.assertRaises(ServiceError) as raised:
                        reloaded.finish_turn(chat_id, copy.deepcopy(changed), failed=changed_failed)
                    self.assertEqual(raised.exception.status, 409)
                self.assertEqual(reloaded.execution(request_id), expected)
                self.assertEqual(reloaded.conversation(chat_id), committed)
                self.assertEqual(len(recorded_executions(reloaded)), pending_before + 1)

    def test_failure_during_execution_insert_rolls_back_every_part_of_terminal_commit(self):
        chat_id, request_id, snapshot = self.prepare()
        before = self.repository.run(request_id)
        with closing(self.repository.connect()) as db, db:
            db.executescript("""
                CREATE FUNCTION reject_execution() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'test interrupted commit' USING ERRCODE='23514'; END;
                $$ LANGUAGE plpgsql;
                CREATE TRIGGER reject_execution BEFORE INSERT ON executions
                FOR EACH ROW EXECUTE FUNCTION reject_execution();
            """)
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.repository.finish_turn(chat_id, self.result(request_id, snapshot))
        self.assertEqual(self.repository.run(request_id), before)
        self.assertEqual(self.repository.conversation(chat_id)['messages'][-1]['status'], 'pending')
        self.assertEqual(recorded_executions(self.repository), [])
        with self.assertRaises(ServiceError) as raised:
            self.repository.execution(request_id)
        self.assertEqual(raised.exception.status, 404)
        with closing(self.repository.connect()) as db, db:
            db.execute('DROP TRIGGER reject_execution ON executions')
        self.repository.finish_turn(chat_id, self.result(request_id, snapshot))
        self.assertEqual(self.repository.run(request_id)['status'], 'complete')
        self.assertEqual(len(recorded_executions(self.repository)), 1)

    def test_call_accounting_and_stage_updates_apply_only_to_running_run(self):
        chat_id, request_id, snapshot = self.prepare()
        self.assertEqual(self.repository.record_run_call(request_id), 2)
        self.assertTrue(self.repository.save_run_stage(request_id, {'id': 'summary', 'text': '正在生成总结。'}))
        self.repository.interrupt_run(request_id, '结果提交中断，可手动继续。')
        self.assertEqual(self.repository.run(request_id)['snapshot']['calls'], 2)
        self.assertEqual(recorded_executions(self.repository), [])
        self.assertFalse(self.repository.save_run_stage(request_id, {'id': 'late', 'text': '过期回调。'}))
        with self.assertRaises(ServiceError) as raised:
            self.repository.record_run_call(request_id)
        self.assertEqual(raised.exception.status, 409)
        self.claim(self.repository, request_id, snapshot)
        self.assertEqual(self.repository.record_run_call(request_id), 3)
        self.repository.finish_turn(chat_id, self.result(request_id, snapshot))
        terminal = self.repository.run(request_id)
        self.assertEqual(self.repository.interrupt_run(request_id, '不能中断终结结果。'), terminal)
        self.assertFalse(self.repository.save_run_stage(request_id, {'id': 'late', 'text': '过期回调。'}))
        with self.assertRaises(ServiceError) as raised:
            self.repository.record_run_call(request_id)
        self.assertEqual(raised.exception.status, 409)

    def test_cancelled_run_is_terminal_but_preserves_failed_assistant_compatibility(self):
        chat_id, request_id, snapshot = self.prepare()
        result = self.result(request_id, snapshot, failed=True, cancelled=True)
        self.repository.finish_turn(chat_id, result, failed=True)
        self.repository.interrupt_chat_turns()
        self.assertEqual(self.repository.run(request_id)['status'], 'cancelled')
        self.assertEqual(self.repository.run(request_id)['stage']['id'], 'cancelled')
        self.assertEqual(self.repository.conversation(chat_id)['messages'][-1]['status'], 'failed')
        with self.assertRaises(ServiceError) as raised:
            self.claim(self.repository, request_id, snapshot)
        self.assertEqual(raised.exception.status, 409)
        self.repository.finish_turn(chat_id, copy.deepcopy(result), failed=True)
        self.assertEqual(len(recorded_executions(self.repository)), 1)
