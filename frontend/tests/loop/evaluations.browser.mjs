import assert from 'node:assert/strict';
import { createServer as createHTTPServer } from 'node:http';
import { createServer as createNetServer } from 'node:net';
import { mkdirSync, writeFileSync } from 'node:fs';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createServer } from 'vite';
import puppeteer from 'puppeteer';
import { startEvaluationService } from './evaluations.fixture.mjs';

const directory = fileURLToPath(new URL(`../../.cache/evaluations-browser/${randomUUID()}/`, import.meta.url));
mkdirSync(directory, { recursive: true });
const calls = [], diagnostics = [], posts = [];
let mode = 'normal', gate;
const gateway = createHTTPServer(async (request, response) => {
  try {
    assert.equal(request.url, '/v1/chat/completions');
    let text = ''; for await (const part of request) text += part;
    const body = JSON.parse(text), payload = JSON.parse(body.messages[1].content);
    assert.equal(body.stream, false);
    assert.equal('checks' in payload, false, 'Rubrics must not leak into model inputs');
    calls.push({ body, payload });
    if (mode === 'delay' && calls.length >= gate.after) { gate.entered = true; await gate.promise; }
    if (response.destroyed) return;
    const strong = payload.instruction.includes('all material facts');
    const source = payload.documentStructure ? payload.documentStructure.blocks.map(block => block.text).join(' ') : payload.documentSummaryParts.map(part => part.overview + ' ' + part.keyPoints.join(' ')).join(' ');
    const output = mode === 'invalid' && strong ? '{invalid-json' : JSON.stringify({ overview: strong ? source : 'This document describes business terms.', keyPoints: [strong ? source : 'The parties describe their arrangement.'] });
    const result = { choices: [{ message: { content: output }, finish_reason: 'stop' }], ...(body.model === 'candidate-model' ? {} : { usage: { prompt_tokens: 41, completion_tokens: 19, total_tokens: 60 } }) };
    response.writeHead(200, { 'Content-Type': 'application/json' }); response.end(JSON.stringify(result));
  } catch (error) { diagnostics.push(String(error)); response.writeHead(500); response.end('{}'); }
});
await new Promise(resolve => gateway.listen(0, '127.0.0.1', resolve));
const gatewayUrl = `http://127.0.0.1:${gateway.address().port}/v1`;
async function freePort() { const server = createNetServer(); await new Promise(resolve => server.listen(0, '127.0.0.1', resolve)); const port = server.address().port; await new Promise(resolve => server.close(resolve)); return port; }
const apiPort = await freePort();
const apiUrl = `http://127.0.0.1:${apiPort}`;
const vite = await createServer({ configFile: fileURLToPath(new URL('../../vite.config.ts', import.meta.url)), cacheDir: fileURLToPath(new URL('../../node_modules/.vite-e2e/evaluations', import.meta.url)), logLevel: 'error', server: { host: '127.0.0.1', port: 0, strictPort: false, proxy: { '/api': { target: apiUrl, changeOrigin: true } } }, define: { 'import.meta.env.VITE_API_URL': JSON.stringify('/api'), 'import.meta.env.VITE_RSI_API_URL': JSON.stringify('/api/rsi') } });
let browser, backend, page;
async function read(path) { const response = await fetch(apiUrl + '/api/rsi/evaluations' + path); assert.equal(response.status, 200); return response.json(); }
async function eventually(work) { let last; for (let index = 0; index < 200; index++) { try { return await work(); } catch (error) { last = error; } await delay(100); } throw last; }
async function selectedRun() { const id = await page.$eval('[data-evaluation-run]', element => element.dataset.evaluationRun); return read('/runs/' + id); }
async function completed(status) { await page.waitForFunction(expected => document.querySelector('[data-evaluation-run]')?.dataset.evaluationStatus === expected, {}, status); return selectedRun(); }
async function launch(candidateStrategy = 'map_reduce') {
  await page.goto(origin + '/evaluations', { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.querySelector('[data-start-evaluation]')?.disabled === false);
  await page.select('[data-evaluation-strategy="candidate"]', candidateStrategy);
  const catalog = await read('/catalog');
  const alternate = catalog.executor.models.find(model => model.model === 'candidate-model'); assert.ok(alternate);
  await page.select('[data-evaluation-model="candidate"]', alternate.id);
  await page.waitForFunction(value => Number(document.querySelector('[data-evaluation-budget]').value) === value, {}, candidateStrategy === 'map_reduce' ? 48 : 24);
  await page.click('[data-start-evaluation]'); await page.waitForSelector('[data-evaluation-run]');
}
let origin;
try {
  await vite.listen(); origin = new URL(vite.resolvedUrls.local[0]).origin;
  const backendOptions = { origin, port: apiPort, gatewayUrl, dataDir: directory + 'api' };
  backend = await startEvaluationService(backendOptions);
  browser = await puppeteer.launch({ headless: 'shell', timeout: 120000 }); page = await browser.newPage(); page.setDefaultTimeout(60000);
  await page.setViewport({ width: 1600, height: 1100 });
  page.on('pageerror', error => diagnostics.push('pageerror: ' + error.message));
  page.on('requestfailed', request => diagnostics.push(`${request.method()} ${request.url()} ${request.failure()?.errorText}`));
  page.on('request', request => { if (request.method() === 'POST' && new URL(request.url()).pathname.includes('/evaluations/runs')) posts.push({ path: new URL(request.url()).pathname, body: JSON.parse(request.postData()) }); });
  await page.goto(origin + '/evaluations', { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.querySelector('[data-start-evaluation]')?.disabled === false);
  assert.equal(calls.length, 0); assert.equal(posts.length, 0);
  assert.equal(await page.$eval('[data-evaluation-budget]', element => Number(element.value)), 24);
  await launch(); const first = await completed('completed');
  assert.equal(first.summary.conclusion, 'improved'); assert.equal(first.summary.qualityConclusion, 'not_established'); assert.equal(first.summary.validPairs, 4);
  assert.equal(first.budget.knownModelCalls, 16); assert.equal(calls.length, 16);
  assert.ok(first.pairs.every(pair => pair.baseline.execution.inputHash === pair.candidate.execution.inputHash));
  assert.deepEqual(first.pairs[0].candidate.execution.attempts.map(attempt => attempt.stage), ['map:1', 'map:2', 'reduce']);
  assert.equal(first.summary.candidate.totalTokens, null); assert.ok(first.summary.baseline.totalTokens > 0);
  assert.doesNotMatch(JSON.stringify(first), /fixture-only-key|Bearer /);
  const firstCalls = calls.length;
  await page.click('[data-refresh-evaluations]'); await page.reload({ waitUntil: 'domcontentloaded' }); await page.waitForSelector('[data-evaluation-status="completed"]');
  await page.click(`[data-evaluation-pair="${first.pairs[1].id}"] button`); await page.waitForSelector(`[data-selected-evaluation-pair="${first.pairs[1].id}"]`);
  assert.ok(new URL(page.url()).searchParams.get('case')); assert.equal(calls.length, firstCalls); assert.equal(posts.length, 1);
  await page.screenshot({ path: directory + 'evaluations-details.png', fullPage: true, waitForFonts: false });
  await page.$eval('.evaluations-page', element => { element.scrollTop = 0; });
  await page.screenshot({ path: directory + 'evaluations-desktop.png', fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.screenshot({ path: directory + 'evaluations-mobile.png', fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 1600, height: 1100 });

  mode = 'delay'; let release; gate = { after: calls.length + 2, entered: false, promise: new Promise(resolve => { release = resolve; }) };
  await launch(); await eventually(() => assert.equal(gate.entered, true));
  await page.waitForSelector('[data-cancel-evaluation]:not(:disabled)', { visible: true });
  await page.click('[data-cancel-evaluation]'); const cancelled = await completed('cancelled'); release(); mode = 'normal';
  assert.notEqual(cancelled.id, first.id, 'Explicitly starting the same configuration creates a new experiment');
  assert.ok(cancelled.pairs.some(pair => pair.baseline.execution || pair.candidate.execution), 'Completed evidence survives cancellation');
  assert.equal(cancelled.summary.conclusion, 'incomplete'); assert.ok(cancelled.summary.validPairs < cancelled.summary.totalPairs);
  const afterCancel = calls.length; await delay(300); assert.equal(calls.length, afterCancel, 'Cancellation never automatically resubmits');

  mode = 'invalid'; await launch('direct'); const failed = await completed('completed');
  assert.ok(failed.summary.failedPairs > 0); assert.equal(failed.summary.validPairs, 0); assert.equal(failed.summary.conclusion, 'incomplete');
  assert.ok(failed.pairs.some(pair => pair.candidate.error && pair.candidate.evaluation === null));
  assert.match(await page.$eval('[data-evaluation-run]', element => element.textContent), /未提供/);
  mode = 'normal'; const beforeOffline = calls.length;
  await backend.close(); backend = undefined;
  await page.click('[data-refresh-evaluations]');
  await page.waitForFunction(() => document.querySelector('[data-evaluation-message]')?.textContent.includes('保留'));
  assert.equal((await page.$eval('[data-evaluation-run]', element => element.dataset.evaluationRun)), failed.id, 'Unavailable API preserves the loaded report');
  assert.equal(calls.length, beforeOffline);
  backend = await startEvaluationService(backendOptions);
  await page.goto(origin + '/evaluations?experiment=' + first.id, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('[data-evaluation-status="completed"]');
  assert.equal((await selectedRun()).id, first.id); assert.equal((await read('/runs')).items.length, 3);
  assert.equal(calls.length, beforeOffline); assert.equal(posts.filter(value => value.path.endsWith('/runs')).length, 3); assert.equal(posts.filter(value => value.path.endsWith('/cancel')).length, 1);
  assert.deepEqual(diagnostics.filter(value => value.startsWith('pageerror:')), []);
  console.log(`Evaluation browser passed: one real Lunar API and HTTP Gateway, ${calls.length} actual model HTTP requests; completed, cancelled, failed arms, loaded offline history and full API restart. Screenshots: ${directory}`);
} catch (error) {
  if (page) await page.screenshot({ path: directory + 'failure.png', fullPage: true, waitForFonts: false }).catch(() => {});
  writeFileSync(directory + 'diagnostics.json', JSON.stringify({ diagnostics, calls, posts, backend: backend?.logs() }, null, 2));
  throw error;
} finally {
  if (browser) await browser.close(); if (backend) await backend.close();
  await vite.close(); gateway.closeAllConnections(); await new Promise(resolve => gateway.close(resolve));
}
