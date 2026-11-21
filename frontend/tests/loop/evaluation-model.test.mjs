import test from 'node:test';
import assert from 'node:assert/strict';
import { activeEvaluation, createEvaluationStarter, evaluationBudget, evaluationProblem, evaluationUrl, recordedNumber, recordedRate, visibleEvaluationPairs } from '../../src/modules/loop/models/evaluation-model.js';

const baseline = { modelId: 'current', prompt: 'Keep uncertainty.', strategyId: 'direct' };
const candidate = { ...baseline, strategyId: 'map_reduce' };
const dataset = { id: 'synthetic', cases: [{}, {}, {}, {}] };
const catalog = { executor: { online: true, models: [{ id: 'current', configured: true }, { id: 'unconfigured', configured: false }], strategies: [{ id: 'direct', maxCalls: 3 }, { id: 'map_reduce', maxCalls: 9 }] }, limits: { maxCalls: 160, maxRepetitions: 3, maxPromptChars: 1600 } };

test('call upper bound uses frozen dataset size, repetitions and both strategies', () => {
  assert.equal(evaluationBudget(dataset, 1, baseline, baseline, catalog.executor.strategies), 24);
  assert.equal(evaluationBudget(dataset, 1, baseline, candidate, catalog.executor.strategies), 48);
  assert.equal(evaluationBudget(dataset, 3, baseline, candidate, catalog.executor.strategies), 144);
  assert.equal(evaluationBudget(dataset, 1, baseline, { ...candidate, strategyId: 'unknown' }, catalog.executor.strategies), null);
  assert.equal(evaluationProblem(catalog, dataset, baseline, candidate, 1, 47), '调用预算须在 48 至 160 之间。');
  assert.equal(evaluationProblem(catalog, dataset, baseline, candidate, 1, 48), '');
});

test('offline and unconfigured models cannot launch while history data is untouched', () => {
  assert.match(evaluationProblem({ ...catalog, executor: { online: false } }, dataset, baseline, candidate, 1, 48), /离线/);
  assert.match(evaluationProblem(catalog, dataset, baseline, { ...candidate, modelId: 'unconfigured' }, 1, 48), /已配置/);
  assert.match(evaluationProblem(catalog, dataset, baseline, { ...candidate, prompt: 'x'.repeat(1601) }, 1, 48), /长度/);
  assert.match(evaluationProblem(catalog, dataset, baseline, candidate, 4, 160), /重复次数/);
  assert.equal(activeEvaluation('interrupted'), false);
  assert.equal(activeEvaluation('queued'), true);
});

test('unreported metrics remain unknown and actual zero remains zero', () => {
  assert.equal(recordedNumber(null), '未提供');
  assert.equal(recordedNumber(undefined), '未提供');
  assert.equal(recordedNumber(0), '0');
  assert.equal(recordedRate(null), '未提供');
  assert.equal(recordedRate(0), '0.0%');
  assert.equal(recordedRate(0.75), '75.0%');
});

test('pair filters retain failures separately from real score comparisons without mutation', () => {
  const pairs = [{ id: 'fail', baseline: { status: 'completed' }, candidate: { status: 'failed' }, comparison: { status: 'incomplete' } }, { id: 'regression', baseline: { status: 'completed' }, candidate: { status: 'completed' }, comparison: { status: 'regressed' } }];
  const original = structuredClone(pairs);
  assert.deepEqual(visibleEvaluationPairs(pairs, 'failed').map(pair => pair.id), ['fail']);
  assert.deepEqual(visibleEvaluationPairs(pairs, 'regressed').map(pair => pair.id), ['regression']);
  assert.deepEqual(visibleEvaluationPairs(pairs, 'incomplete').map(pair => pair.id), ['fail']);
  assert.deepEqual(pairs, original);
});

test('evaluation deep links encode stable experiment and pair identities', () => {
  const url = new URL(evaluationUrl('run /?中文', 'case /&2'), 'http://test');
  assert.equal(url.pathname, '/evaluations');
  assert.equal(url.searchParams.get('experiment'), 'run /?中文');
  assert.equal(url.searchParams.get('case'), 'case /&2');
  assert.equal(url.searchParams.has('run'), false);
});

test('unknown POST result retries one request while successful or explicitly new experiments get new ids', async () => {
  const sent = []; let fail = true, sequence = 0;
  const starter = createEvaluationStarter(async body => { sent.push(body); if (fail) throw Error('response lost'); return { run: { id: body.requestId } }; }, () => 'request-' + (++sequence));
  const body = { datasetId: 'fixed', baseline, candidate };
  await assert.rejects(starter.start(body), /response lost/);
  fail = false;
  assert.equal((await starter.start(body)).run.id, 'request-1');
  assert.equal((await starter.start(body)).run.id, 'request-2', 'a successful run never captures future experiments with identical config');
  fail = true; await assert.rejects(starter.start(body)); starter.reset();
  fail = false; assert.equal((await starter.start(body)).run.id, 'request-4', 'explicitly copying a new experiment clears an ambiguous pending request');
  assert.deepEqual(sent.slice(0, 3).map(value => value.requestId), ['request-1', 'request-1', 'request-2']);
});
