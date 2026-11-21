import copy
import unittest
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4

from tests.loop import test_legal as fixtures
from lunar_api.loop.legal.collection import select
from lunar_api.loop.review.fixtures import sample_record
from lunar_api.loop.review.repository import ReviewRepository


class CollectionTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.LegalTests.asyncSetUp
    asyncTearDown = fixtures.LegalTests.asyncTearDown
    search = fixtures.LegalTests.search
    run_once = fixtures.LegalTests.run_once

    async def scoped_result(self, task='ny-delivery'):
        state = (await self.business_client.get('/api/legal/state')).json()
        head = self.business_repo.head()
        skill = {**copy.deepcopy(fixtures.PLAN), 'id': 'legal-skill-' + str(uuid4())[:8],
                 'parentId': head['id'], 'model': state['model'], 'runtimeVersion': state['runtimeVersion']}
        self.business_repo.publish(skill, head, state['model'], str(uuid4()))
        return await self.search(task)

    async def listing(self, collection='selected'):
        response = await self.client.get('/api/rsi/review', params={'collection': collection})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_failures_are_selected_and_retries_keep_first_policy_decision(self):
        result = await self.search()
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '0'}):
            identifier = self.service.record(result)
        initial = self.app.state.loop.reviews.detail(identifier)
        self.assertTrue(initial['collection']['selected'])
        self.assertEqual(initial['collection']['priority'], 'high')
        self.assertIn('check:constraints', initial['collection']['signals'])
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '100'}):
            self.assertEqual(self.service.record(result), identifier)
        reopened = ReviewRepository(self.store.path).detail(identifier)
        self.assertEqual(reopened['collection'], initial['collection'])
        self.assertEqual(reopened['fingerprint'], initial['fingerprint'])
        self.assertEqual(len((await self.listing())['cases']), 1)

    async def test_passed_search_is_sampled_stably_and_skipped_trace_stays_accessible(self):
        result = await self.scoped_result()
        self.assertTrue(result['evaluation']['passed'])
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '0'}):
            identifier = self.service.record(result)
        self.assertEqual((await self.listing())['cases'], [])
        self.assertEqual((await self.listing('skipped'))['cases'][0]['id'], identifier)
        response = await self.client.get('/api/rsi/review/requests/' + result['id'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['collection']['category'], 'unsampled')
        self.assertEqual(response.json()['turns'][0]['steps'], result['trace'])
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '100'}):
            sampled = {**result, 'id': str(uuid4())}
            decision = select(sampled)
            self.assertEqual(decision, select(sampled))
            self.assertEqual(decision['category'], 'sample')
            self.service.record(sampled)
        stats = (await self.listing())['collectionStats']
        self.assertEqual(stats, {'total': 2, 'selected': 1, 'validation': 0, 'skipped': 1})
        self.assertEqual(len((await self.listing('all'))['cases']), 2)

    async def test_greeting_is_skipped_but_partial_failure_is_selected(self):
        result = await self.scoped_result()
        result.update(kind='reply', text='你好，请告诉我检索地区。', sources=[],
                      evaluation={'notApplicable': True, 'passed': True, 'checks': []})
        result['task']['question'] = '你好'
        result['trace'] = [{'id': 'understand', 'kind': 'understand_question', 'name': '理解问题',
                            'status': 'success', 'durationMs': 1, 'input': None, 'output': {'mode': 'reply'}}]
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '100'}):
            identifier = self.service.record(result)
        self.assertEqual(self.app.state.loop.reviews.detail(identifier)['collection']['category'], 'routine')
        self.assertEqual((await self.listing())['cases'], [])
        result.update(id=str(uuid4()), kind='error', traceCoverage='partial')
        result['trace'][0]['status'] = 'error'
        decision = select(result)
        self.assertTrue(decision['selected'])
        self.assertEqual(decision['category'], 'problem')

    async def test_explicit_correction_links_previous_turn_but_shortening_is_ordinary(self):
        result = await self.scoped_result()
        first = self.service.record(result)
        result.update(id=str(uuid4()), previousRequestId=result['id'], conversationId='controlled-chat')
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '0'}):
            result['task']['question'] = '把刚才的内容再简短一点，举个例子。'
            self.assertFalse(select(result)['selected'])
            result['task']['question'] = '引用不对，刚才我限定的是纽约州。'
            identifier = self.service.record(result)
        value = self.app.state.loop.reviews.detail(identifier)['collection']
        self.assertEqual(value['category'], 'correction')
        self.assertTrue(value['selected'])
        previous = self.app.state.loop.reviews.for_request(value['previousRequestId'])
        self.assertEqual(previous['id'], first)
        result.pop('previousRequestId')
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '0'}):
            self.assertFalse(select(result)['selected'])

    async def test_honest_empty_result_is_not_a_failure_but_missing_existing_data_is(self):
        result = await self.scoped_result('ma-empty')
        self.assertEqual(result['sources'], [])
        self.assertTrue(result['evaluation']['passed'])
        with patch.dict('os.environ', {'RSI_LEGAL_SAMPLE_PERCENT': '0'}):
            self.assertFalse(select(result)['selected'])
            check = next(c for c in result['evaluation']['checks'] if c['id'] == 'retrieval')
            check['passed'] = False; result['evaluation']['passed'] = False
            self.assertEqual(select(result)['category'], 'problem')

    async def test_regression_runs_are_archived_separately_and_reset_clears_decisions(self):
        run = await self.run_once()
        self.assertEqual(run['status'], 'published')
        self.assertEqual((await self.listing())['cases'], [])
        self.assertEqual((await self.listing('validation'))['collectionStats']['validation'], 8)
        result = run['pairs'][0]['before']
        self.assertEqual(result['executionKind'], 'evaluation')
        identifier = self.service.record(result)
        self.assertEqual(self.app.state.loop.reviews.detail(identifier)['collection']['category'], 'validation')
        await self.client.post('/api/rsi/reset')
        self.assertEqual((await self.listing('all'))['collectionStats']['total'], 0)
        with closing(self.app.state.loop.reviews.connect()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM review_collection').fetchone()[0], 0)

    async def test_manual_import_cannot_spoof_screening_and_legacy_snapshots_remain_readable(self):
        sample = sample_record(); sample['collection'] = {'selected': False, 'category': 'routine'}
        response = await self.client.post('/api/rsi/review/import', json=sample)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['case']['collection']['category'], 'manual')
        self.assertTrue(response.json()['case']['collection']['selected'])
        result = await self.search()
        identifier = self.service.record(result)
        with closing(self.app.state.loop.reviews.connect()) as db, db:
            db.execute('DELETE FROM review_collection WHERE case_id=?', (identifier,))
        decision = self.app.state.loop.reviews.detail(identifier)['collection']
        self.assertEqual(decision['category'], 'legacy')
        self.assertFalse(decision['selected'])
        self.assertEqual((await self.client.get('/api/rsi/review?collection=invalid')).status_code, 400)
