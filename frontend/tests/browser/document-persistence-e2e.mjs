import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createServer } from 'vite';
import puppeteer from 'puppeteer';
import { freeFixturePort, startLunarApiFixture } from './fixtures/lunar-api-fixture.mjs';

// A private PostgreSQL schema, cookie, files and ports: never touches user data.
const directory = fileURLToPath(new URL(`../../.cache/document-persistence/${randomUUID()}/`, import.meta.url));
mkdirSync(directory, { recursive: true });
const apiPort = await freeFixturePort();
const apiUrl = `http://127.0.0.1:${apiPort}`;
const html = '<!doctype html><html><head><title>Persistence fixture</title></head><body><p id="body">Original document</p></body></html>';
const vite = await createServer({
  root: fileURLToPath(new URL('../..', import.meta.url)),
  cacheDir: fileURLToPath(new URL('../../node_modules/.vite-e2e/document-persistence', import.meta.url)),
  logLevel: 'error',
  server: { host: '127.0.0.1', port: 0, strictPort: false, watch: null, proxy: { '/api': { target: apiUrl, changeOrigin: true } } },
  define: Object.fromEntries(Object.entries({
    VITE_API_URL: '/api', VITE_CORE_API_URL: '/api', VITE_AI_EDITOR_ENDPOINT: '/api/ai-editor/chat',
    VITE_AI_RETRIEVAL_ENDPOINT: '/unused-retrieval',
  }).map(([key, value]) => ['import.meta.env.' + key, JSON.stringify(value)])),
});
let backend, browser, page;
const errors = [];
async function eventually(work) {
  let last;
  for (let attempt = 0; attempt < 150; attempt++) {
    try { return await work(); } catch (error) { last = error; }
    await delay(100);
  }
  throw last;
}
async function jsonResponse(response) {
  const body = await response.json();
  assert.ok(response.ok, `HTTP ${response.status}: ${JSON.stringify(body)}`);
  return body;
}
async function clickText(text, scope = 'body') {
  await page.bringToFront();
  if (scope === 'body') await page.waitForFunction(() => ![...document.querySelectorAll('.ant-modal-wrap')]
    .some(element => getComputedStyle(element).display !== 'none'), { polling: 100 });
  const match = await page.waitForFunction((label, rootSelector) => [...document.querySelectorAll(rootSelector)]
    .flatMap(root => [...root.querySelectorAll('wt-button,button,[role="tab"],.wt-tab-bar-item')])
    .find(element => element.textContent.replace(/\s/g, '') === label.replace(/\s/g, '') && element.getBoundingClientRect().width > 0), { polling: 100 }, text, scope);
  try { await match.asElement().asLocator().click(); } finally { await match.dispose(); }
}
async function status(value) {
  await page.waitForFunction(expected => document.querySelector('[aria-label="文档保存状态"]')?.textContent.trim() === expected, { polling: 100 }, value);
}
async function draftCount() {
  return page.evaluate(() => Object.keys(localStorage).filter(key => key.startsWith('lunar-document-draft:v1:')).length);
}
async function richText() {
  return page.$eval('.ProseMirror #body', element => element.textContent);
}
async function waitForEditing() {
  await page.waitForSelector('.ProseMirror[contenteditable="true"] #body');
}
async function typeRich(text) {
  await waitForEditing();
  await page.click('.ProseMirror #body');
  await page.keyboard.press('End');
  await page.keyboard.type(text);
}
async function route(path) {
  await page.evaluate(async next => {
    const { default: router } = await import('/src/app/router/index.tsx');
    void router.navigate(next);
  }, path);
}
async function readDocument(id) {
  return jsonResponse(await backend.fetch('/api/review-cases/' + id));
}
async function replaceDocument(id, content, version, leaseId) {
  return backend.fetch('/api/review-cases/' + id + '/html', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ html: content, expected_version: version, lease_id: leaseId }),
  });
}

try {
  await vite.listen();
  const origin = new URL(vite.resolvedUrls.local[0]).origin;
  backend = await startLunarApiFixture({ origin, port: apiPort, mode: 'studio', dataDir: directory + 'api' });
  const files = new FormData();
  files.append('files', new Blob(['%PDF-1.4\n%%EOF'], { type: 'application/pdf' }), 'fixture.pdf');
  files.append('files', new Blob([html], { type: 'text/html' }), 'fixture.html');
  const uploaded = await jsonResponse(await backend.fetch('/api/files', { method: 'POST', body: files }));
  const review = await jsonResponse(await backend.fetch('/api/review-cases', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
      pdf_file_id: uploaded.files.find(file => file.file_type === 'application/pdf').file_id,
      html_file_id: uploaded.files.find(file => file.file_type === 'text/html').file_id,
    }),
  }));
  const id = review.review_case_id;
  let activeLeaseId;
  browser = await puppeteer.launch({ headless: 'shell', timeout: 120000 });
  page = await browser.newPage();
  page.setDefaultTimeout(45000);
  page.setDefaultNavigationTimeout(120000);
  await page.setViewport({ width: 1500, height: 1000 });
  const session = await page.createCDPSession();
  await session.send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: directory });
  page.on('pageerror', error => errors.push(error.message));
  page.on('response', response => {
    const request = response.request();
    if (!response.ok() || new URL(response.url()).pathname !== `/api/review-cases/${id}/edit-lease`) return;
    const { lease_id: leaseId, acquire } = JSON.parse(request.postData());
    if (acquire !== false) activeLeaseId = leaseId;
  });
  page.on('dialog', dialog => void dialog.accept());
  await page.evaluateOnNewDocument(() => { window.close = () => { window.__closeCalled = true; }; });
  await backend.authenticatePage(page);
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await route('/human-loop/' + id);
  await waitForEditing();
  await status('已保存');
  assert.equal(await draftCount(), 0);

  console.log('Persistence: dirty tracking, rich undo and raw undo preserve clean baseline');
  await typeRich(' locally edited');
  await status('未保存');
  await eventually(async () => assert.equal(await draftCount(), 1));
  await page.locator('[aria-label="Undo"]').click();
  await status('已保存');
  assert.equal(await richText(), 'Original document');
  await clickText('Raw Editor');
  const rawEditor = '.html-editor__code.html-editor__pane--active .cm-content[contenteditable="true"]';
  await page.waitForSelector(rawEditor + ' .cm-line', { visible: true });
  await page.waitForFunction(() => !document.querySelector('.html-editor__code-format')?.disabled);
  await status('已保存');
  // Mode switching restores the source selection asynchronously. Wait for layout,
  // then focus the editable root instead of clicking its mostly empty center.
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await page.focus(rawEditor);
  await page.waitForFunction(selector => {
    const content = document.querySelector(selector);
    return document.activeElement === content && content.closest('.cm-editor').classList.contains('cm-focused');
  }, {}, rawEditor);
  await page.keyboard.down('Control'); await page.keyboard.press('End'); await page.keyboard.up('Control');
  await page.keyboard.type('<!--raw draft-->');
  await page.waitForFunction(selector => document.querySelector(selector)?.textContent.includes('<!--raw draft-->'), {}, rawEditor);
  await status('未保存');
  await page.keyboard.down('Control'); await page.keyboard.press('z'); await page.keyboard.up('Control');
  await status('已保存');
  await clickText('Rich Text Editor');
  await page.waitForSelector('.html-editor__lunar.html-editor__pane--active .ProseMirror #body');

  console.log('Persistence: refresh offers explicit recovery and successful save clears recovered drafts');
  await typeRich(' recover me');
  await status('未保存');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitForEditing();
  await status('已保存');
  assert.equal(await richText(), 'Original document');
  await clickText('恢复草稿');
  await status('未保存');
  assert.equal(await richText(), 'Original document recover me');
  await page.locator('[title="Save HTML"]').click();
  await status('已保存');
  assert.match((await readDocument(id)).html, /Original document recover me/);
  await eventually(async () => assert.equal(await draftCount(), 0));

  console.log('Persistence: stale save returns conflict and never overwrites another save');
  const before = await readDocument(id);
  await typeRich(' my conflicting work');
  await status('未保存');
  const remote = html.replace('Original document', 'Server latest version');
  assert.equal((await replaceDocument(id, remote, before.html_version)).status, 423);
  assert.ok(activeLeaseId);
  await jsonResponse(await replaceDocument(id, remote, before.html_version, activeLeaseId));
  await page.locator('[title="Save HTML"]').click();
  await status('版本冲突');
  assert.match(await richText(), /my conflicting work/);
  assert.equal((await readDocument(id)).html, remote);
  await clickText('下载当前修改');
  const download = directory + 'fixture-未保存.html';
  await eventually(() => assert.ok(existsSync(download)));
  assert.match(readFileSync(download, 'utf8'), /my conflicting work/);
  await page.screenshot({ path: directory + 'conflict.png', fullPage: true });
  await clickText('加载最新版本');
  await clickText('加载最新版本', '.ant-modal-content');
  await status('已保存');
  assert.equal(await richText(), 'Server latest version');
  await page.waitForFunction(() => document.body.textContent.includes('发现未保存的本机草稿'));
  assert.ok(await draftCount() > 0, 'Reload latest keeps conflicting local work recoverable');
  await clickText('放弃草稿');
  await page.waitForFunction(() => !document.body.textContent.includes('发现未保存的本机草稿'));

  console.log('Persistence: dirty close cancel and SPA back keep edits, explicit leave keeps draft');
  await typeRich(' navigation draft');
  await status('未保存');
  await page.locator('[aria-label="Close document"]').click();
  await page.waitForSelector('.ant-modal-content');
  await clickText('继续编辑', '.ant-modal-content');
  await page.waitForFunction(() => !document.querySelector('.ant-modal-content'));
  assert.match(await richText(), /navigation draft/);
  await page.goBack();
  await page.waitForSelector('.ant-modal-content');
  await clickText('继续编辑', '.ant-modal-content');
  await page.waitForFunction(() => !document.querySelector('.ant-modal-content'), { polling: 100 });
  await status('未保存');
  await page.locator('[aria-label="Close document"]').click();
  await page.waitForSelector('.ant-modal-content');
  await clickText('直接离开', '.ant-modal-content');
  await page.waitForFunction(() => location.pathname === '/files-center');
  assert.equal(await page.evaluate(() => window.__closeCalled), true);
  assert.ok(await draftCount() > 0);
  await route('/human-loop/' + id);
  await waitForEditing();
  await status('已保存');
  await clickText('放弃草稿');
  await page.locator('[aria-label="Close document"]').click();
  await page.waitForFunction(() => location.pathname === '/files-center');
  assert.equal(await page.$('.ant-modal-content'), null, 'Clean close needs no confirmation');

  console.log('Persistence: account switch keeps private draft isolated and restores it for its owner');
  await route('/human-loop/' + id);
  await status('已保存');
  await typeRich(' private owner draft');
  await status('未保存');
  await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
  await page.evaluate(async () => {
    const response = await fetch('/api/auth/register', { method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: 'otherfixture', password: 'Other fixture password 123!' }) });
    if (!response.ok) throw Error('Could not register isolated second user: ' + response.status);
  });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.body.textContent.includes('Unable to load HTML'));
  assert.equal(await page.evaluate(() => document.body.textContent.includes('private owner draft')), false);
  assert.equal(await page.evaluate(() => document.body.textContent.includes('恢复草稿')), false);
  await page.evaluate(async () => {
    const response = await fetch('/api/auth/login', { method: 'POST', credentials: 'include',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: 'browserfixture', password: 'Browser fixture password 123!' }) });
    if (!response.ok) throw Error('Could not return to fixture owner: ' + response.status);
  });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitForEditing();
  await status('已保存');
  await clickText('恢复草稿');
  await status('未保存');
  assert.match(await richText(), /private owner draft/);
  await page.locator('[aria-label="Close document"]').click();
  await clickText('保存后离开', '.ant-modal-content');
  await page.waitForFunction(() => location.pathname === '/files-center');
  const finalHtml = await page.evaluate(async documentId => {
    const response = await fetch('/api/review-cases/' + documentId, { credentials: 'include' });
    if (!response.ok) throw Error('Final document read failed: ' + response.status);
    return (await response.json()).html;
  }, id);
  assert.match(finalHtml, /private owner draft/);
  assert.deepEqual(errors, []);
  console.log('Document persistence browser checks passed. Screenshot: ' + directory + 'conflict.png');
} catch (error) {
  if (page && !page.isClosed()) {
    await page.screenshot({ path: directory + 'failure.png', fullPage: true }).catch(() => undefined);
    writeFileSync(directory + 'failure.html', await page.content().catch(() => ''), 'utf8');
    const diagnostics = await page.evaluate(() => ({
      url: location.href, closedCalled: window.__closeCalled, status: document.querySelector('[aria-label="文档保存状态"]')?.textContent,
    })).catch(() => ({}));
    writeFileSync(directory + 'diagnostics.json', JSON.stringify({ errors, page: diagnostics }, null, 2), 'utf8');
  }
  throw error;
} finally {
  await browser?.close();
  await backend?.cleanup();
  await vite.close();
}
