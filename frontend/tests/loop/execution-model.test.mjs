import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { artifactStatusText, executionLink, selectedRun, selectedStep, stepStatus } from '../../src/modules/loop/models/execution-model.js';

const fixture = name => JSON.parse(readFileSync(new URL(`../../../contracts/agent-run-v1/fixtures/${name}.json`, import.meta.url), 'utf8'));

test('selects tasks by application and stable id without merging equal titles', () => {
  const studio = fixture('summary-waiting');
  const legal = { ...fixture('search-completed'), id: studio.id, title: studio.title };
  assert.equal(selectedRun([legal, studio], studio.id, 'studio'), studio);
  assert.equal(selectedRun([legal, studio], legal.id, 'legal-search'), legal);
  assert.equal(selectedRun([legal, studio], 'missing', 'studio'), undefined);
  assert.equal(selectedRun([legal, studio], '', 'studio'), studio);
});

test('deep links retain the application namespace and encode task ids', () => {
  const url = new URL(executionLink({ application: 'studio', id: 'task /?&中文' }), 'http://test');
  assert.equal(url.pathname, '/flows');
  assert.equal(url.searchParams.get('view'), 'runs');
  assert.equal(url.searchParams.get('application'), 'studio');
  assert.equal(url.searchParams.get('task'), 'task /?&中文');
  assert.equal(url.searchParams.has('run'), false);
});

test('waiting for confirmation is its own real step and retains the recorded inputs', () => {
  const run = fixture('summary-waiting');
  const original = structuredClone(run);
  const step = selectedStep(run);
  assert.equal(step.kind, 'human-review');
  assert.equal(stepStatus(step, run), 'waiting_for_user');
  assert.deepEqual(step.input, { proposalId: 'proposal-demo' });
  assert.equal(selectedStep(run, 'map-1'), run.steps[0]);
  assert.deepEqual(run, original);
  const withoutHuman = { ...run, steps: run.steps.filter(item => item.kind !== 'human-review') };
  assert.equal(selectedStep(withoutHuman).id, 'map-1');
  assert.equal(withoutHuman.steps.length, 3);
});

test('accepted editor changes do not claim Core persistence; obsolete is not user rejection', () => {
  const accepted = fixture('summary-accepted');
  const waiting = fixture('summary-waiting');
  const obsolete = fixture('proposal-obsolete');
  assert.equal(artifactStatusText(accepted.artifacts[0]), '已应用到编辑器；文件保存未记录');
  assert.equal(artifactStatusText(waiting.artifacts[0]), '等待用户确认');
  assert.equal(artifactStatusText(obsolete.artifacts[0]), '预览已失效');
  assert.equal(artifactStatusText({ status: 'rejected' }), '用户已拒绝');
  assert.equal(selectedStep(accepted, 'human-review').status, 'completed');
  assert.equal(selectedStep(accepted).id, 'human-review');
});
