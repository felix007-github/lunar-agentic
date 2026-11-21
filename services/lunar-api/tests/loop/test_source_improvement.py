import copy
import json
import unittest
from uuid import uuid4

from tests.loop import test_legal as fixtures
from lunar_api.loop.review.fixtures import sample_record


class SourceImprovementTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.LegalTests.asyncSetUp
    asyncTearDown=fixtures.LegalTests.asyncTearDown
    search=fixtures.LegalTests.search
    run_once=fixtures.LegalTests.run_once

    async def source(self):
        result=await self.search('ny-delivery')
        # A public question need not be identical to any fixed benchmark prompt.
        result['id']=str(uuid4());result['task']['id']='chat:'+result['id']
        result['task']['question']='请查纽约州2024年起的合同交付资料，回答时给出引用。'
        payload=json.loads(result['messages'][-1]['content']);payload['question']=result['task']['question']
        result['messages'][-1]['content']=json.dumps(payload,ensure_ascii=False)
        result['messages'][1:1]=[{'role':'user','content':'请把总结写得简短一些。'},{'role':'assistant','content':'好的。'}]
        result['trace'][-1]['input']['messages']=copy.deepcopy(result['messages'])
        self.business_repo.save_execution(result,'public')
        identifier=self.service.record(result)
        return result,self.app.state.loop.reviews.detail(identifier)

    async def start_source(self,review):
        return await self.client.post('/api/rsi/legal/runs',json={'dataScope':'selected_request','sourceReviewId':review['id'],'expectedFingerprint':review['fingerprint'],'expectedReviewRevision':review['revision']})

    async def test_execution_metadata_is_optional_and_does_not_change_exact_source_trace_binding(self):
        for execution in (None, {'engine':'langgraph','graph':'legal-search/v1','version':'1.2.22'}):
            with self.subTest(execution=execution):
                result=await self.search('ny-delivery')
                result['id']=str(uuid4())
                result.pop('execution',None)
                if execution is not None:result['execution']=execution
                self.business_repo.save_execution(result,'public')
                identifier=self.service.record(result)
                review=self.app.state.loop.reviews.detail(identifier)
                self.assertEqual(review['turns'][0]['steps'],result['trace'])
                if execution is None:self.assertNotIn('execution',review['turns'][0])
                else:self.assertEqual(review['turns'][0]['execution'],execution)
                business=(await self.business_client.get('/api/legal/state')).json()
                source=await self.service.source_for(identifier,business)
                self.assertEqual(source['requestId'],result['id'])
                self.assertEqual(source['execution']['trace'],review['turns'][0]['steps'])

    async def test_selected_request_drives_proposal_replay_holdout_and_publication(self):
        original,review=await self.source();original_snapshot=copy.deepcopy(self.business_repo.execution(original['id']))
        before_calls=len(self.ai.calls)+len(self.provider.calls)
        available=(await self.client.get('/api/rsi/legal/reviews/'+review['id'])).json()
        self.assertTrue(available['eligible'],available['reason'])
        self.assertEqual(len(self.ai.calls)+len(self.provider.calls),before_calls)
        response=await self.start_source(review);self.assertEqual(response.status_code,202,response.text)
        await self.service.task;run=self.service.repository.run(response.json()['run']['id'])
        self.assertEqual(run['status'],'published',run.get('reason'))
        self.assertEqual(run['source']['requestId'],original['id'])
        self.assertEqual(run['source']['fingerprint'],review['fingerprint'])
        self.assertEqual(run['pairs'][0]['before']['task']['question'],original['task']['question'])
        self.assertEqual(run['pairs'][0]['after']['replayOf'],original['id'])
        self.assertEqual(run['pairs'][0]['before']['messages'][:-1],original['messages'][:-1])
        self.assertEqual(run['pairs'][0]['after']['messages'][:-1],original['messages'][:-1])
        self.assertTrue(run['gate']['passed'])
        self.assertLessEqual(run['calls'],9)
        proposal=json.loads(run['proposalTrace']['messages'][-1]['content'])
        self.assertEqual(proposal['observedRequest']['id'],original['id'])
        self.assertNotIn('新泽西州',run['proposalTrace']['messages'][-1]['content'])
        self.assertEqual(self.business_repo.execution(original['id']),original_snapshot)
        result=await self.search();self.assertEqual(result['skillId'],run['candidate']['id'])
        history=(await self.client.get('/api/rsi/legal/reviews/'+review['id'])).json()
        self.assertEqual(history['runs'][0]['id'],run['id'])
        self.assertFalse(history['eligible'],'the original skill is stale after publishing')

    async def test_wrong_fingerprint_and_imported_snapshots_never_start_models(self):
        _,review=await self.source();calls=len(self.provider.calls)
        review['fingerprint']='invalid'
        self.assertEqual((await self.start_source(review)).status_code,409)
        imported=(await self.client.post('/api/rsi/review/import',json=sample_record())).json()['case']
        self.assertEqual((await self.start_source(imported)).status_code,400)
        self.assertEqual(len(self.provider.calls),calls);self.assertEqual(self.ai.calls,[])
        self.assertEqual(self.service.repository.runs(),[])

    async def test_stale_model_and_skill_sources_are_rejected_without_a_proposal(self):
        original,review=await self.source()
        self.provider.model='changed-model'
        self.assertEqual((await self.start_source(review)).status_code,409)
        self.provider.model='controlled-business-model'
        await self.run_once()
        calls=len(self.ai.calls)
        self.assertEqual((await self.start_source(review)).status_code,409)
        self.assertEqual(len(self.ai.calls),calls)

    async def test_passed_original_stops_after_replay_without_forcing_a_change(self):
        await self.run_once()
        result=await self.search('ny-delivery');identifier=self.service.record(result)
        review=self.app.state.loop.reviews.detail(identifier);calls=len(self.ai.calls)
        response=await self.start_source(review);self.assertEqual(response.status_code,202,response.text)
        await self.service.task;run=self.service.repository.run(response.json()['run']['id'])
        self.assertEqual(run['status'],'no_issue');self.assertEqual(len(self.ai.calls),calls)
        self.assertNotIn('candidate',run);self.assertEqual(len(run['pairs']),1)

    async def test_candidate_regression_failure_preserves_business_head(self):
        original,review=await self.source();self.ai.bad_candidate=True
        response=await self.start_source(review);await self.service.task
        run=self.service.repository.run(response.json()['run']['id'])
        self.assertEqual(run['status'],'rejected')
        self.assertEqual(self.business_repo.head()['id'],original['skillId'])
