import { startLunarApiFixture, stopFixtureProcess } from '../fixtures/lunar-api-fixture.mjs';
import puppeteer from 'puppeteer';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { startTools } from '../fixtures/tools.fixture.mjs';
import { viteFixtureArgs } from '../fixtures/vite.fixture.mjs';

const business = fileURLToPath(new URL('../../../../services/lunar-api/', import.meta.url));
const app = fileURLToPath(new URL('../../../', import.meta.url));
async function port() {
  const server = createServer(); await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const result = server.address().port; await new Promise(resolve => server.close(resolve)); return result;
}
const apiPort = await port(), uiPort = await port(), toolsPort = await port();
const directory = join(business, '.cache', 'browser', randomUUID()); mkdirSync(directory, { recursive: true });
const api = 'http://127.0.0.1:' + apiPort, ui = 'http://127.0.0.1:' + uiPort;
const env = { ...process.env, LUNAR_API_PORT: String(apiPort), LUNAR_FRONTEND_PORT: String(uiPort) };
const children = []; let browser, backend;
function launch(command, args, cwd) {
  const child = spawn(command, args, { cwd, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child); let logs = '';
  child.stdout.on('data', value => logs += value); child.stderr.on('data', value => logs += value); child.on('error', error => child.launchError = error);
  child.logs = () => logs; return child;
}
async function startBackend() { return startLunarApiFixture({ mode: 'recovery', origin: ui, port: apiPort, dataDir: directory, toolsUrl: 'http://127.0.0.1:' + toolsPort + '/mcp' }); }
async function ready(url, child) {
  for (let index = 0; index < 200; index++) {
    if (child.launchError) throw child.launchError;
    if (child.exitCode !== null) throw Error(child.logs());
    try { if ((await fetch(url)).ok) return; } catch {}
    await delay(100);
  }
  throw Error('Service did not start: ' + child.logs());
}
async function stop(child) { await stopFixtureProcess(child); }
const calls = () => existsSync(join(directory, 'calls.jsonl')) ? readFileSync(join(directory, 'calls.jsonl'), 'utf8').trim().split('\n').filter(Boolean).map(line => JSON.parse(line).kind) : [];
try {
  await startTools(launch, toolsPort);
  backend = await startBackend();
  const runtime = (await backend.fetch(api + '/api/legal/state').then(response => response.json())).runtimeVersion;
  const frontend = launch(process.execPath, viteFixtureArgs('search-recovery'), app); await ready(ui, frontend);
  browser = await puppeteer.launch({ headless: true, protocolTimeout: 30000 });
  const page = await browser.newPage(), errors = [], resumes = [];
  await backend.authenticatePage(page);
  page.setDefaultTimeout(30000); await page.setViewport({ width: 1440, height: 1000 });
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => { if (new URL(request.url()).pathname.endsWith('/resume')) resumes.push({ method: request.method(), body: request.postData() }); });
  await page.goto(ui+'/search', { waitUntil: 'domcontentloaded' }); await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  await page.type('#message', '纽约州2024年以后合同交付资料。'); await page.click('#send');
  await page.waitForFunction(() => document.querySelector('.assistant.streaming')?.textContent.includes('重启前的临时预览'));
  for (let index = 0; !existsSync(join(directory, 'summary-ready')) && index < 100; index++) await delay(50);
  assert.ok(existsSync(join(directory, 'summary-ready')));
  const requestId = await page.$eval('.assistant[data-message-request]', element => element.getAttribute('data-message-request'));
  assert.deepEqual(calls(), ['understand', 'summary']);
  await backend.close({ force: true }); // A hard process stop preserves checkpoints, unlike explicit HTTP cancellation.
  writeFileSync(join(directory, 'allow-summary'), 'continue');
  backend = await startBackend();
  await backend.authenticatePage(page);
  assert.equal((await backend.fetch(api + '/api/legal/state').then(response => response.json())).runtimeVersion, runtime);
  await page.reload({ waitUntil: 'domcontentloaded' }); await page.waitForSelector('[data-resume-request]');
  await page.waitForNetworkIdle({ idleTime: 200 });
  const run = await backend.fetch(api + '/api/legal/chat/requests/' + encodeURIComponent(requestId) + '/run').then(response => response.json());
  assert.equal(run.status, 'interrupted'); assert.equal(run.resumable, true);
  assert.ok(run.completedSteps.includes('understand_question')); assert.ok(run.completedSteps.includes('open_documents'));
  assert.equal(await page.$eval('[data-saved-stage]', element => element.textContent), '已保存进度：' + run.stage.text);
  assert.doesNotMatch(await page.$eval('#messages', element => element.textContent), /重启前的临时预览/);
  assert.equal(await page.$$('.message').then(elements => elements.length), 2);
  assert.equal(await page.$('#refresh'), null);
  assert.deepEqual(calls(), ['understand', 'summary']); assert.deepEqual(resumes, [], 'reload and GET run never resume automatically');
  await page.setViewport({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.screenshot({ path: join(directory, 'search-recovery-mobile.png'), fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 1440, height: 1000 });

  let conflict = true, failReadRefresh = false, replacedConversation;
  await page.setRequestInterception(true);
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path.endsWith('/resume') && conflict) {
      conflict = false;
      return request.respond({ status: 409, contentType: 'application/json', body: JSON.stringify({ error: '恢复状态已变化，请刷新后重试。' }) });
    }
    if (failReadRefresh && (path === '/api/legal/state' || path.startsWith('/api/legal/conversations/'))) {
      return request.respond({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: '测试只读刷新暂时不可用。' }) });
    }
    if (replacedConversation && path.startsWith('/api/legal/conversations/')) {
      return request.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(replacedConversation) });
    }
    request.continue();
  });
  await page.$eval('[data-resume-request]', button => { button.click(); button.click(); });
  await page.waitForFunction(() => document.querySelector('#status')?.textContent.includes('恢复状态已变化'));
  await page.waitForFunction(() => document.querySelector('[data-resume-request]')?.disabled === false);
  assert.equal(resumes.length, 1); assert.deepEqual(calls(), ['understand', 'summary']);
  assert.equal(await page.$$('.message').then(elements => elements.length), 2, '409 refresh preserves the original two messages');
  failReadRefresh = true;
  await page.click('[data-resume-request]');
  await page.waitForSelector('.assistant.streaming');
  assert.doesNotMatch(await page.$eval('#messages', element => element.textContent), /重启前的临时预览/);
  assert.equal(await page.$eval('#send', element => element.disabled), true);
  await page.waitForSelector('.assistant.complete'); await page.waitForFunction(() => document.querySelector('#message')?.disabled === false);
  assert.match(await page.$eval('#status', element => element.textContent), /回答完成/, 'a failed read-only list refresh cannot invalidate a completed saved reply');
  assert.equal(await page.$('.assistant.failed'), null);
  failReadRefresh = false;
  assert.equal(resumes.length, 2); assert.ok(resumes.every(request => request.method === 'POST' && request.body === '{}'));
  assert.deepEqual(calls(), ['understand', 'summary', 'summary'], 'resume may redo uncommitted summary but never repeats completed understanding');
  const chat = await backend.fetch(api + '/api/legal/chat/requests/' + encodeURIComponent(requestId)).then(response => response.json());
  assert.equal(chat.messages.length, 2); assert.equal(chat.messages[1].requestId, requestId);
  assert.equal(chat.messages[1].run.status, 'complete');
  assert.equal(await page.$$('.message').then(elements => elements.length), 2);
  assert.equal(await page.$eval('.assistant', element => element.getAttribute('data-message-request')), requestId);
  assert.equal(await page.$('[data-resume-request]'), null);
  assert.ok(await page.$$('.citations a').then(elements => elements.length) > 0);
  await page.reload({ waitUntil: 'domcontentloaded' }); await page.waitForSelector('.assistant.complete');
  assert.deepEqual(calls(), ['understand', 'summary', 'summary']); assert.equal(resumes.length, 2);

  // Historical and terminal runs do not acquire a resume action from the current service.
  for (const status of ['failed', 'cancelled', 'running', 'interrupted', undefined]) {
    replacedConversation = structuredClone(chat);
    if (status === undefined) delete replacedConversation.messages[1].run;
    else replacedConversation.messages[1].run = { ...run, status, resumable: false, reason: '模型或执行版本已变化，请重新提问。' };
    replacedConversation.messages[1].status = status === 'interrupted' ? 'interrupted' : 'complete';
    await page.reload({ waitUntil: 'domcontentloaded' }); await page.waitForSelector('.assistant');
    assert.equal(await page.$('[data-resume-request]'), null, `${status || 'legacy'} has no resume action`);
    if (status === 'interrupted') assert.match(await page.$eval('.run-recovery', element => element.textContent), /模型或执行版本已变化/);
  }
  assert.deepEqual(errors, []); assert.deepEqual(calls(), ['understand', 'summary', 'summary']); assert.equal(resumes.length, 2);
  console.log('PASS: hard restart, saved progress, read-only reload/status, explicit resume, 409 recovery, same request and two messages, checkpoint reuse, terminal/legacy compatibility and mobile. No real AI calls.');
  console.log('Artifacts: ' + directory);
} catch (error) {
  if (browser) for (const page of await browser.pages()) console.error('PAGE', page.url(), await page.evaluate(() => document.body.innerText.slice(0, 2500)).catch(() => ''));
  throw error;
} finally {
  if (browser) { await Promise.race([browser.close().catch(() => {}), delay(5000)]); browser.process()?.kill(); }
  await backend?.cleanup();await Promise.all(children.map(stop));
}
