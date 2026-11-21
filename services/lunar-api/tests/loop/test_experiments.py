import asyncio
import copy
import hashlib
import json
import shutil
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import lunar_gateway

from lunar_api.loop.api.application import create_app
from lunar_api.loop.evaluation.experiments import checks as checks_module
from lunar_api.loop.evaluation.experiments.checks import comparison, evaluate
from lunar_api.loop.evaluation.experiments.client import OrchestratorClient, ExecutorNetworkError
from lunar_api.studio.core.errors import ServiceError as StudioError
from lunar_api.loop.evaluation.experiments.common import digest, encode
from lunar_api.loop.evaluation.experiments.suite import DATASET_PATH, load_dataset
from lunar_api.loop.storage.store import Store

CANONICAL = Path(__file__).resolve().parents[4] / 'contracts' / 'agent-evaluation-v1' / 'datasets' / 'studio-summary-v1.json'


class NoAI:
    def public(self):
        return {'configured': False, 'model': 'never-used'}

    async def answer_once(self, _messages):
        raise AssertionError('Experiments must use the isolated Orchestrator, not RSI generation')


class NoLegal:
    url = 'http://127.0.0.1:1'

    async def state(self):
        raise AssertionError('Experiments cannot inspect or publish legal skills')


class ControlledExecutor:
    def __init__(self):
        self.identity = {
            'schemaVersion': 'studio-evaluator/v1', 'fingerprint': 'a' * 64,
            'models': [{'id': identifier, 'label': identifier, 'model': identifier + '-actual',
                        'revision': 'controlled-1', 'configured': True, 'fingerprint': marker * 64}
                       for identifier, marker in (('current', 'b'), ('alternate', 'c'))],
            'strategies': [{'id': 'direct', 'label': 'Direct', 'maxCalls': 3}, {'id': 'map_reduce', 'label': 'Map/reduce', 'maxCalls': 9}],
            'maxPromptChars': 1600, 'timeoutSeconds': 120,
            'parameters': {'transportRetries': 0, 'temperature': None, 'seed': None},
        }
        self.calls = []
        self.catalog_calls = 0
        self.offline = False
        self.block_at = None
        self.entered, self.release = asyncio.Event(), asyncio.Event()
        self.cancelled = False
        self.fail_candidate = False
        self.fail_case = None
        self.network_at = None
        self.reject_at = None
        self.mismatch_at = None
        self.with_usage = True
        self.before_execute = None
        async def catalog():
            self.catalog_calls += 1
            if self.offline:
                raise StudioError(503, 'executor-offline', 'controlled offline executor')
            return copy.deepcopy(self.identity)

        async def execute(body):
            self.calls.append(copy.deepcopy(body))
            if self.before_execute:
                self.before_execute(body)
            ordinal = len(self.calls)
            if ordinal == self.block_at:
                self.entered.set()
                try:
                    await self.release.wait()
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
            if ordinal == self.network_at:
                raise ExecutorNetworkError()
            if ordinal == self.reject_at:
                raise StudioError(409, 'evaluation-identity-changed', 'Controlled stale executor')
            model = next(item for item in self.identity['models'] if item['id'] == body['variant']['modelId'])
            candidate = body['variant']['prompt'].startswith('Produce an English summary covering')
            failed = self.fail_candidate and candidate and (self.fail_case is None or self.fail_case == body['caseId'])
            source = ' '.join(block['text'] for block in body['input']['documentStructure']['blocks'])
            output = {'overview': source if candidate else 'A concise business document overview.',
                      'keyPoints': [source] if candidate else ['The document describes a business arrangement.']}
            text = json.dumps(output)
            count = 3 if body['variant']['strategyId'] == 'map_reduce' else 1
            usage = {'inputTokens': 10, 'outputTokens': 5, 'totalTokens': 15} if self.with_usage else None
            attempts = [{'index': index + 1, 'stage': 'direct' if count == 1 else f'map_reduce:{index + 1}',
                         'status': 'failed' if failed else 'completed', 'startedAt': '2026-11-19T08:00:00Z', 'elapsedMs': 10,
                         'messages': [{'role': 'system', 'content': body['variant']['prompt']},
                                      {'role': 'user', 'content': json.dumps(body['input'])}],
                         'output': {'text': text, 'truncated': False, 'originalCharacters': len(text),
                                    'sha256': hashlib.sha256(text.encode()).hexdigest()}, 'usage': usage}
                        for index in range(count)]
            response = {'executionId': body['executionId'], 'caseId': body['caseId'], 'inputHash': body['inputHash'],
                        'executorFingerprint': self.identity['fingerprint'], 'modelFingerprint': model['fingerprint'],
                        'status': 'failed' if failed else 'completed', 'summary': None if failed else output,
                        'attempts': attempts,
                        'metrics': {'modelCalls': count, 'elapsedMs': 1000 if self.fail_case == body['caseId'] and not candidate else count * 10,
                                    'inputTokens': count * 10 if usage else None, 'outputTokens': count * 5 if usage else None,
                                    'totalTokens': count * 15 if usage else None, 'cost': None}}
            if failed:
                response['error'] = {'code': 'controlled-model-failure', 'message': 'No valid final summary'}
            if ordinal == self.mismatch_at:
                response['inputHash'] = 'd' * 64
            return response

        self.catalog = catalog
        self.execute = execute

    def client(self):
        return OrchestratorClient(self)


class ExperimentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / '.cache' / 'experiment-tests'
        self.directory = self.root / str(uuid4())
        self.store = Store(self.directory)
        self.executor = ControlledExecutor()
        self.app = create_app(self.store, NoAI(), NoLegal(), evaluation_client=self.executor.client())
        self.service = self.app.state.loop.experiments
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://127.0.0.1:4319',
                                        headers={'Origin': 'http://127.0.0.1:5100'})
        self.catalog = (await self.client.get('/api/rsi/evaluations/catalog')).json()

    async def asyncTearDown(self):
        await self.service.close()
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    def request(self):
        return {'requestId': str(uuid4()), 'datasetId': self.catalog['datasets'][0]['id'], 'datasetHash': self.catalog['datasets'][0]['hash'],
                'evaluatorFingerprint': self.catalog['evaluator']['fingerprint'], 'executorFingerprint': self.catalog['executor']['fingerprint'],
                'baseline': copy.deepcopy(self.catalog['defaults']['baseline']), 'candidate': copy.deepcopy(self.catalog['defaults']['candidate']),
                'repetitions': 1, 'maxCalls': 24}

    async def start(self, body=None):
        response = await self.client.post('/api/rsi/evaluations/runs', json=body or self.request())
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()['run']

    async def finish(self):
        await asyncio.wait_for(self.service.task, 10)
        return self.service.repository.detail(self.service.run_id)

    def test_bundled_dataset_matches_canonical_and_original_wording_passes_checks(self):
        self.assertEqual(DATASET_PATH.read_bytes(), CANONICAL.read_bytes())
        dataset = load_dataset()
        self.assertEqual(len(dataset['cases']), 4)
        self.assertEqual(digest(dataset), self.catalog['datasets'][0]['hash'])
        for case in dataset['cases']:
            source = ' '.join(block['text'] for block in case['input']['documentStructure']['blocks'])
            result = evaluate({'overview': source, 'keyPoints': [source]}, case['checks'])
            self.assertTrue(result['passed'], (case['id'], result))
        missing = dataset['cases'][-1]
        result = evaluate({'overview': 'A procurement agreement has been signed.',
                           'keyPoints': ['Neither a delivery date nor the contract price has been provided.']}, missing['checks'])
        self.assertTrue(next(item['passed'] for item in result['checks'] if item['id'] == 'missing_information'))
        modified = copy.deepcopy(dataset)
        modified['cases'][0]['checks'][0]['terms'].append('changed')
        self.assertNotEqual(digest(modified), digest(dataset))

    async def test_paired_execution_freezes_inputs_and_configs_without_publishing_or_leaking_checks(self):
        before = copy.deepcopy(self.store.state)
        head = copy.deepcopy(self.app.state.loop.evolution.repository.head())
        user_runs = self.app.state.loop.executions.listing()
        body = self.request()
        body['candidate'].update(modelId='alternate', strategyId='map_reduce')
        body.update(maxCalls=48)
        def reserved(request):
            saved = self.service.repository.detail(self.service.run_id)
            self.assertGreater(saved['budget']['reservedCalls'], 0)
            self.assertEqual(saved['budget']['reservedCalls'], request['maxCalls'])
        self.executor.before_execute = reserved
        initial = await self.start(body)
        body['candidate']['prompt'] = 'Caller mutation must not alter the frozen run'
        final = await self.finish()
        self.assertEqual(initial['status'], 'queued')
        self.assertEqual(final['status'], 'completed')
        self.assertEqual(final['budget'], {'maxCalls': 48, 'knownModelCalls': 16, 'unknownCallUpperBound': 0, 'reservedCalls': 0})
        self.assertEqual(final['summary']['conclusion'], 'improved')
        self.assertEqual(final['summary']['qualityConclusion'], 'not_established')
        self.assertEqual(final['summary']['validPairs'], 4)
        self.assertEqual(final['summary']['baseline']['modelCalls'], 4)
        self.assertEqual(final['summary']['candidate']['modelCalls'], 12)
        self.assertEqual(final['summary']['candidate']['totalTokens'], 180)
        self.assertIsNone(final['summary']['candidate']['cost'])
        by_case = {case['id']: case for case in final['dataset']['cases']}
        for index, pair in enumerate(final['pairs']):
            self.assertEqual(pair['order'], ['baseline', 'candidate'] if index % 2 == 0 else ['candidate', 'baseline'])
            self.assertEqual(pair['input'], by_case[pair['caseId']]['input'])
            arms = [call for call in self.executor.calls if call['caseId'] == pair['caseId']]
            self.assertEqual(len(arms), 2)
            self.assertEqual(arms[0]['input'], arms[1]['input'])
            self.assertEqual(arms[0]['inputHash'], arms[1]['inputHash'])
            self.assertEqual(pair['inputHash'], digest(pair['input']))
            for call in arms:
                self.assertEqual(set(call['input']), {'documentStructure'})
                self.assertNotIn('checks', call)
                self.assertNotIn('expected', call)
                self.assertNotIn('payment_condition', json.dumps(call))
        self.assertEqual(self.store.state, before)
        self.assertEqual(self.app.state.loop.evolution.repository.head(), head)
        self.assertEqual(self.app.state.loop.executions.listing(), user_runs)
        self.assertEqual(self.app.state.loop.legal.repository.runs(), [])
        self.assertEqual(self.app.state.loop.legal.repository.memories(), [])

    async def test_cached_request_is_offline_safe_and_concurrent_duplicates_do_not_execute_twice(self):
        self.executor.block_at = 1
        body = self.request()
        run = await self.start(body)
        await self.executor.entered.wait()
        duplicates = await asyncio.gather(*(self.client.post('/api/rsi/evaluations/runs', json=body) for _ in range(4)))
        self.assertTrue(all(item.status_code == 202 and item.json()['run']['id'] == run['id'] for item in duplicates))
        self.assertEqual(len(self.executor.calls), 1)
        changed = copy.deepcopy(body)
        changed['candidate']['prompt'] += ' different'
        self.assertEqual((await self.client.post('/api/rsi/evaluations/runs', json=changed)).status_code, 409)
        self.assertEqual((await self.client.post('/api/rsi/evaluations/runs', json=self.request())).status_code, 409)
        self.executor.release.set()
        final = await self.finish()
        self.executor.offline = True
        catalog_count, actual = self.executor.catalog_calls, len(self.executor.calls)
        duplicate = await self.client.post('/api/rsi/evaluations/runs', json=body)
        self.assertEqual(duplicate.status_code, 202)
        self.assertEqual(duplicate.json()['run'], final)
        self.assertEqual(self.executor.catalog_calls, catalog_count)
        listing = (await self.client.get('/api/rsi/evaluations/runs')).json()['items']
        self.assertEqual(len(listing), 1)
        self.assertNotIn('pairs', listing[0])
        self.assertEqual((await self.client.get('/api/rsi/evaluations/runs/' + run['id'])).json(), final)
        self.assertEqual(len(self.executor.calls), actual)

    async def test_preflight_versions_budget_models_and_origin_reject_before_execution(self):
        mutations = [lambda value: value.update(maxCalls=23), lambda value: value.update(repetitions=True),
                     lambda value: value.update(endpoint='http://outside'),
                     lambda value: value['candidate'].update(modelId='not-allowlisted')]
        for mutation in mutations:
            value = self.request()
            mutation(value)
            self.assertEqual((await self.client.post('/api/rsi/evaluations/runs', json=value)).status_code, 400)
        for key in ('datasetHash', 'evaluatorFingerprint', 'executorFingerprint'):
            value = self.request()
            value[key] = 'f' * 64
            self.assertEqual((await self.client.post('/api/rsi/evaluations/runs', json=value)).status_code, 409)
        value = self.request()
        self.assertEqual((await self.client.post('/api/rsi/evaluations/runs', json=value, headers={'Origin': 'http://outside'})).status_code, 403)
        self.executor.identity['models'][0]['configured'] = False
        self.assertEqual((await self.client.post('/api/rsi/evaluations/runs', json=value)).status_code, 503)
        self.executor.offline = True
        offline = await self.client.get('/api/rsi/evaluations/catalog')
        self.assertEqual(offline.status_code, 200)
        self.assertFalse(offline.json()['executor']['online'])
        self.assertEqual(len(offline.json()['datasets'][0]['cases']), 4)
        self.assertEqual(self.executor.calls, [])

    async def test_partial_model_failure_is_not_zero_score_and_metrics_use_same_pair_cohort(self):
        self.executor.fail_candidate = True
        self.executor.fail_case = 'delivery-condition'
        self.executor.with_usage = False
        await self.start()
        run = await self.finish()
        self.assertEqual(run['status'], 'completed')
        self.assertEqual(run['summary']['conclusion'], 'incomplete')
        self.assertEqual(run['summary']['validPairs'], 3)
        self.assertEqual(run['summary']['failedPairs'], 1)
        pair = run['pairs'][0]
        self.assertIsNone(pair['candidate']['evaluation'])
        self.assertIsNone(pair['comparison']['scoreDelta'])
        self.assertEqual(run['summary']['baseline']['meanElapsedMs'], 10)
        self.assertEqual(run['summary']['candidate']['meanElapsedMs'], 10)
        self.assertIsNone(run['summary']['baseline']['inputTokens'])
        self.assertEqual(run['budget']['knownModelCalls'], 8)

    async def test_network_unknown_reserves_upper_bound_and_evidence_mismatch_is_fatal(self):
        self.executor.network_at = 1
        await self.start()
        run = await self.finish()
        self.assertEqual(run['budget'], {'maxCalls': 24, 'knownModelCalls': 7, 'unknownCallUpperBound': 3, 'reservedCalls': 0})
        self.assertEqual(run['summary']['conclusion'], 'incomplete')
        self.assertIsNone(run['summary']['baseline']['modelCalls'])
        self.assertEqual(len(self.executor.calls), 8)
        self.executor.network_at, self.executor.mismatch_at = None, 9
        await self.start()
        failed = await self.finish()
        self.assertEqual(failed['status'], 'failed')
        self.assertEqual(failed['budget']['unknownCallUpperBound'], 3)
        self.assertEqual(failed['budget']['knownModelCalls'], 0)
        self.assertEqual(failed['summary']['validPairs'], 0)
        self.assertEqual(failed['pairs'][0]['baseline']['error']['code'], 'executor-evidence-mismatch')
        self.assertEqual(len(self.executor.calls), 9)

    async def test_http_preflight_failure_stops_without_claiming_model_attempts(self):
        self.executor.reject_at = 1
        await self.start()
        run = await self.finish()
        self.assertEqual(run['status'], 'failed')
        self.assertEqual(run['budget'], {'maxCalls': 24, 'knownModelCalls': 0, 'unknownCallUpperBound': 0, 'reservedCalls': 0})
        self.assertEqual(len(self.executor.calls), 1)

    async def test_cancel_retains_baseline_and_unknown_allocation_and_is_idempotent(self):
        self.executor.block_at = 2
        run = await self.start()
        await self.executor.entered.wait()
        before = self.service.repository.detail(run['id'])
        self.assertEqual(before['pairs'][0]['baseline']['status'], 'completed')
        self.assertEqual(before['budget']['reservedCalls'], 3)
        self.assertEqual((await self.client.post('/api/rsi/reset')).status_code, 409)
        self.assertEqual((await self.client.post(f"/api/rsi/evaluations/runs/{run['id']}/cancel", json={'retry': True})).status_code, 400)
        response = await self.client.post(f"/api/rsi/evaluations/runs/{run['id']}/cancel", json={})
        self.assertEqual(response.status_code, 200)
        saved = response.json()['run']
        self.assertEqual(saved['status'], 'cancelled')
        self.assertTrue(self.executor.cancelled)
        self.assertEqual(saved['pairs'][0]['baseline'], before['pairs'][0]['baseline'])
        self.assertEqual(saved['budget']['knownModelCalls'], 1)
        self.assertEqual(saved['budget']['unknownCallUpperBound'], 3)
        self.assertEqual(saved['budget']['reservedCalls'], 0)
        self.assertEqual(saved['summary']['conclusion'], 'incomplete')
        duplicate = await self.client.post(f"/api/rsi/evaluations/runs/{run['id']}/cancel", json={})
        self.assertEqual(duplicate.json()['run'], saved)
        self.assertEqual(len(self.executor.calls), 2)

    async def test_queued_cancellation_and_restart_preserve_partial_evidence_without_resume(self):
        queued = await self.service.start(self.request())
        cancelled = await self.service.cancel(queued['id'])
        self.assertEqual(cancelled['status'], 'cancelled')
        self.assertEqual(self.executor.calls, [])
        self.executor.block_at = 2
        run = await self.start()
        await self.executor.entered.wait()
        crashed = self.service.repository.detail(run['id'])
        await self.service.close()
        with closing(self.service.repository.connect()) as db, db:
            db.execute('UPDATE evaluation_experiments SET status=?,data=? WHERE id=?', ('running', encode(crashed), run['id']))
        self.executor.offline = True
        app = create_app(Store(self.directory), NoAI(), NoLegal(), evaluation_client=self.executor.client())
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1:4319') as restarted:
            saved = (await restarted.get('/api/rsi/evaluations/runs/' + run['id'])).json()
            self.assertEqual(saved['status'], 'interrupted')
            self.assertEqual(saved['pairs'][0]['baseline'], crashed['pairs'][0]['baseline'])
            self.assertEqual(saved['pairs'][0]['candidate']['status'], 'interrupted')
            self.assertEqual(saved['budget']['knownModelCalls'], 1)
            self.assertEqual(saved['budget']['unknownCallUpperBound'], 3)
            self.assertEqual(saved['budget']['reservedCalls'], 0)
            self.assertEqual(saved['summary']['conclusion'], 'incomplete')
        self.assertEqual(len(self.executor.calls), 2)

    async def test_evaluator_implementation_changes_invalidate_new_requests_not_saved_history(self):
        source = self.directory / 'changed-checks.py'
        source.write_text('# changed evaluator implementation\n', encoding='utf-8')
        with patch.object(checks_module, '__file__', str(source)):
            app = create_app(self.store, NoAI(), NoLegal(), evaluation_client=self.executor.client())
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1:4319', headers={'Origin': 'http://127.0.0.1:5100'}) as other:
            changed = (await other.get('/api/rsi/evaluations/catalog')).json()
            self.assertNotEqual(changed['evaluator']['fingerprint'], self.catalog['evaluator']['fingerprint'])
            rejected = await other.post('/api/rsi/evaluations/runs', json=self.request())
            self.assertEqual(rejected.status_code, 409)
        self.assertEqual(self.executor.calls, [])

    async def test_shared_gateway_fingerprint_invalidates_new_evaluations_but_preserves_offline_cache(self):
        body = self.request()
        await self.start(body)
        original = await self.finish()
        calls = len(self.executor.calls)
        with patch.object(lunar_gateway, 'implementation_fingerprint', return_value='f' * 64):
            app = create_app(self.store, NoAI(), NoLegal(), evaluation_client=self.executor.client())
        self.executor.offline = True
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1:4319',
                                     headers={'Origin': 'http://127.0.0.1:5100'}) as other:
            changed = (await other.get('/api/rsi/evaluations/catalog')).json()
            self.assertNotEqual(changed['evaluator']['fingerprint'], self.catalog['evaluator']['fingerprint'])
            cached = await other.post('/api/rsi/evaluations/runs', json=body)
            self.assertEqual(cached.status_code, 202)
            self.assertEqual(cached.json()['run'], original)
            stale = {**body, 'requestId': str(uuid4())}
            self.assertEqual((await other.post('/api/rsi/evaluations/runs', json=stale)).status_code, 409)
        self.assertEqual(len(self.executor.calls), calls)
        self.assertEqual(self.service.repository.detail(original['id']), original)

    def test_critical_regression_cannot_be_hidden_by_higher_score(self):
        before = {'status': 'completed', 'evaluation': {'score': 50, 'checks': [{'id': 'critical', 'critical': True, 'passed': True}]}}
        after = {'status': 'completed', 'evaluation': {'score': 90, 'checks': [{'id': 'critical', 'critical': True, 'passed': False}]}}
        pair = {'baseline': before, 'candidate': after}
        result = comparison(pair)
        self.assertEqual(result, {'status': 'regressed', 'scoreDelta': 40, 'criticalRegressions': ['critical']})
        missing = copy.deepcopy(pair)
        missing['candidate'].update(status='failed', evaluation=None)
        self.assertEqual(comparison(missing)['status'], 'incomplete')

    def test_checks_are_case_insensitive_and_report_date_currency_and_negation_limits(self):
        case = load_dataset()['cases'][2]
        summary = {'overview': 'CORRECTED delivery is 2027-01-23 and the contract price is USD 75,000.',
                   'keyPoints': ['The earlier 2027-01-09 notice was superseded.']}
        self.assertTrue(evaluate(summary, case['checks'])['passed'])
        summary['keyPoints'].append('Another deadline is 2028-02-02 with $9,999.')
        result = evaluate(summary, case['checks'])
        failures = {item['id'] for item in result['checks'] if not item['passed']}
        self.assertTrue({'date_boundary', 'amount_boundary'} <= failures)
