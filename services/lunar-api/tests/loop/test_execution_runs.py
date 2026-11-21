import copy
import json
import shutil
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.execution.contracts import validate_snapshot
from lunar_api.loop.storage.store import Store

FIXTURES = Path(__file__).resolve().parents[4] / 'contracts' / 'agent-run-v1' / 'fixtures'


def fixture(name):
    return json.loads((FIXTURES / (name + '.json')).read_text(encoding='utf-8'))


class UnusedAI:
    calls = 0

    def public(self):
        return {'configured': False, 'model': 'never-called', 'host': 'test'}

    async def answer_once(self, _messages):
        self.calls += 1
        raise AssertionError('Reading runs must not invoke a model')


class OfflineLegal:
    url = 'http://127.0.0.1:1'

    async def state(self):
        raise AssertionError('Execution observation must not depend on Legal Search availability')


class ExecutionRunTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / '.cache' / 'execution-tests'
        self.directory = self.root / str(uuid4())
        self.store = Store(self.directory)
        self.ai = UnusedAI()
        self.app = create_app(self.store, self.ai, OfflineLegal())
        self.repository = self.app.state.loop.executions
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://127.0.0.1:4319')

    async def asyncTearDown(self):
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    async def post(self, value):
        try:return httpx.Response(200,json=await self.app.state.loop.ingest_snapshot(value))
        except ServiceError as error:return httpx.Response(error.status,json={'error':error.message})

    def test_canonical_contract_fixtures_and_relevant_invalid_boundaries(self):
        paths = list(FIXTURES.glob('*.json'))
        self.assertEqual(len(paths), 4)
        for path in paths:
            with self.subTest(fixture=path.name):
                value = json.loads(path.read_text(encoding='utf-8'))
                self.assertEqual(validate_snapshot(value), value)
        mutations = [
            lambda value: value.update(revision=True),
            lambda value: value.update(unknown='not a v1 field'),
            lambda value: value.update(events=[]),
            lambda value: value['events'][0].update(sequence=2),
            lambda value: value['steps'].append(copy.deepcopy(value['steps'][0])),
            lambda value: value['steps'][0].update(durationMs=float('nan')),
            lambda value: value['artifacts'][0].update(metadata=[]),
            lambda value: value.update(createdAt='not a date'),
        ]
        for mutation in mutations:
            value = fixture('summary-waiting')
            mutation(value)
            with self.assertRaises(ServiceError) as raised:
                validate_snapshot(value)
            self.assertEqual(raised.exception.status, 400)
        historical = fixture('search-completed')
        historical['steps'][0].pop('startedAt', None)
        self.assertEqual(validate_snapshot(historical), historical)

    async def test_snapshots_are_idempotent_can_skip_revisions_and_survive_offline_restart(self):
        waiting, accepted = fixture('summary-waiting'), fixture('summary-accepted')
        first = copy.deepcopy(waiting)
        first.update(revision=1, status='running', kind='document-chat', steps=[], artifacts=[])
        first['events'] = first['events'][:1]
        first['subject'].pop('revision')
        first['correlation'] = {}
        self.assertEqual((await self.post(first)).status_code, 200)
        self.assertEqual((await self.post(accepted)).status_code, 200)
        for value in (accepted, accepted, waiting, first):
            response = await self.post(value)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), accepted)
        await self.client.aclose()
        self.app = create_app(Store(self.directory), self.ai, OfflineLegal())
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://127.0.0.1:4319')
        response = await self.client.get('/api/rsi/runs/' + accepted['id'], params={'application': 'studio'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), accepted)
        self.assertEqual((await self.client.get('/api/rsi/runs', params={'application': 'studio'})).json(), {'items': [accepted]})
        self.assertEqual((await self.client.get('/api/rsi/runs', params={'application': 'legal-search'})).json(), {'items': []})
        self.assertEqual(self.ai.calls, 0)
        with closing(self.repository.connect()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM execution_events').fetchone()[0], len(accepted['events']))

    async def test_conflicting_revisions_identities_events_and_late_success_are_rejected(self):
        accepted = fixture('summary-accepted')
        self.repository.ingest(accepted)
        mutations = [
            lambda value: value.update(title='changed at same revision'),
            lambda value: value['events'][0]['data'].update(turnId='rewritten'),
        ]
        for mutate in mutations:
            value = copy.deepcopy(accepted)
            mutate(value)
            self.assertEqual((await self.post(value)).status_code, 409)
        mutations = [
            lambda value: value['subject'].update(id='different-document'),
            lambda value: value['subject'].update(revision=99),
            lambda value: value['execution'].update(version='changed'),
            lambda value: value['correlation'].update(turnId='changed'),
            lambda value: value['correlation'].update(requestIds=['reduce-1']),
            lambda value: value.update(kind='document-edit'),
            lambda value: value.update(events=value['events'][:-1]),
            lambda value: value.update(status='running'),
        ]
        for mutate in mutations:
            value = copy.deepcopy(accepted)
            value['revision'] += 1
            mutate(value)
            self.assertEqual((await self.post(value)).status_code, 409)
        old = fixture('summary-waiting')
        old['events'][0]['data']['turnId'] = 'rewritten stale event'
        self.assertEqual((await self.post(old)).status_code, 409)
        self.assertEqual(self.repository.detail(accepted['id'], 'studio'), accepted)
        failed = fixture('summary-waiting')
        failed.update(id='failed-task', status='failed')
        self.repository.ingest(failed)
        failed.update(revision=20, status='completed')
        self.assertEqual((await self.post(failed)).status_code, 409)

    def test_projection_and_event_append_commit_atomically(self):
        value = fixture('summary-accepted')
        self.repository.ingest(value)
        changed = copy.deepcopy(value)
        changed['revision'] += 1
        changed['events'].append({'id': 'extra', 'sequence': len(changed['events']) + 1, 'type': 'observed',
                                  'occurredAt': changed['updatedAt'], 'data': {}})
        with closing(self.repository.connect()) as db, db:
            db.execute("CREATE TRIGGER block_projection BEFORE UPDATE ON execution_runs BEGIN SELECT RAISE(ABORT,'controlled failure'); END;")
        with self.assertRaises(sqlite3.IntegrityError):
            self.repository.ingest(changed)
        self.assertEqual(self.repository.detail(value['id'], 'studio'), value)
        with closing(self.repository.connect()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM execution_events').fetchone()[0], len(value['events']))

    async def test_private_http_ingress_is_absent_and_sink_restricts_application(self):
        value = fixture('summary-waiting')
        self.assertEqual((await self.client.post('/internal/runs/snapshots', json=value)).status_code, 404)
        for headers in ({'X-Agent-Service': 'legal-search'}, {'X-Agent-Service': 'orchestrator', 'Origin': 'http://127.0.0.1:5100'}):
            self.assertEqual((await self.client.post('/internal/runs/snapshots', json=value, headers=headers)).status_code, 404)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, client=('203.0.113.1', 1234)), base_url='http://127.0.0.1:4319') as remote:
            self.assertEqual((await remote.post('/internal/runs/snapshots', json=value, headers={'X-Agent-Service': 'orchestrator'})).status_code, 404)
        self.assertEqual((await self.post(fixture('search-completed'))).status_code, 403)
        self.assertEqual((await self.client.get('/api/rsi/runs?application=other')).status_code, 400)
        self.assertEqual((await self.client.get('/api/rsi/runs/missing?application=studio')).status_code, 404)
        self.assertEqual(self.repository.listing(), [])

    async def test_legal_result_projects_real_executor_without_changing_review_path(self):
        result = {
            'id': 'legal-result', 'createdAt': '2026-11-19T08:00:00Z', 'task': {'title': '法律资料搜索', 'question': '检索问题'},
            'skillId': 'legal-skill-v1', 'model': {'model': 'controlled'}, 'text': '实际资料摘要',
            'summary': {'conclusion': '实际资料摘要', 'points': [], 'limitations': '合成资料'},
            'trace': [{'id': 'search', 'kind': 'search_documents', 'name': '检索资料', 'status': 'success',
                       'durationMs': 12, 'input': {'query': '合同'}, 'output': {'documents': []}}],
            'evaluation': {'passed': True, 'checks': []},
            'execution': {'engine': 'langgraph', 'graph': 'legal-search/v1', 'version': '1.2.22'},
        }
        review_id = self.app.state.loop.legal.record(result)
        self.assertEqual(self.app.state.loop.legal.record(result), review_id)
        response = await self.client.get('/api/rsi/runs/legal-result?application=legal-search')
        self.assertEqual(response.status_code, 200, response.text)
        observed = response.json()
        self.assertEqual(observed['execution'], {'engine': 'langgraph', 'workflow': 'legal-search/v1', 'version': '1.2.22'})
        self.assertEqual(observed['createdAt'], result['createdAt'])
        self.assertNotIn('startedAt', observed['steps'][0])
        self.assertEqual(observed['steps'][0]['durationMs'], 12)
        self.assertEqual(observed['steps'][0]['input'], result['trace'][0]['input'])
        self.assertEqual(len(observed['events']), 1)
        self.assertEqual(self.app.state.loop.reviews.detail(review_id)['turns'][0]['steps'], result['trace'])
        self.assertNotIn('evaluation', observed)

    async def test_large_legal_evidence_keeps_original_review_and_bounded_observation(self):
        result = {
            'id': 'large-legal-result', 'createdAt': '2026-11-19T08:00:00Z',
            'task': {'title': '大输入的原始搜索', 'question': '保留已有审核证据'},
            'skillId': 'legal-skill-v1', 'model': {'model': 'controlled'}, 'text': '完整来源在审核记录中。',
            'summary': {'conclusion': '摘要', 'points': [{'text': '资料要点' * 500, 'citationIds': ['demo']} for _ in range(5)], 'limitations': '合成资料'},
            'trace': [{'id': 'search', 'kind': 'search_documents', 'name': '检索资料', 'status': 'success',
                       'durationMs': None, 'input': {'messages': '原始资料' * 12000}, 'output': {'documents': '检索原文' * 12000}}],
            'evaluation': {'passed': True, 'checks': []},
            'execution': {'engine': 'langgraph', 'graph': 'legal-search/v1', 'version': '1.2.22'},
        }
        self.assertLess(len(json.dumps(result, ensure_ascii=False).encode('utf-8')), 450000)
        response = httpx.Response(200,json=await self.app.state.loop.record_legal(result))
        self.assertEqual(response.status_code, 200, response.text)
        review = self.app.state.loop.reviews.detail(response.json()['reviewId'])
        self.assertEqual(review['turns'][0]['steps'], result['trace'])
        observed = self.repository.detail(result['id'], 'legal-search')
        for value in (observed['steps'][0]['input'], observed['steps'][0]['output'], observed['artifacts'][0]['preview']):
            self.assertIs(value['truncated'], True)
            self.assertGreater(value['originalBytes'], 16000)
            self.assertEqual(len(value['sha256']), 64)
        self.assertLessEqual(len(json.dumps(observed, ensure_ascii=False, separators=(',', ':')).encode('utf-8')), 400000)
