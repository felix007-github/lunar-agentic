import assert from 'node:assert/strict';
import { EventEmitter, once } from 'node:events';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer';
import { createServer } from 'vite';
import { freeFixturePort, startLunarApiFixture } from './fixtures/lunar-api-fixture.mjs';
import { startCoreFixture } from './fixtures/orchestrator-fixture.mjs';

const apiPort = await freeFixturePort();
const webPort = await freeFixturePort();
const holderFrames = new EventEmitter();
const holderConnections = new Map();
const vite = await createServer({
  root: fileURLToPath(new URL('../..', import.meta.url)),
  cacheDir: fileURLToPath(new URL('../../node_modules/.vite-e2e/document-edit-lease', import.meta.url)),
  logLevel: 'error',
  server: {
    host: '127.0.0.1', port: webPort, watch: null,
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${apiPort}`, changeOrigin: true,
        configure(proxy) {
          proxy.on('proxyRes', (response, request, connection) => {
            const { pathname } = new URL(request.url, 'http://fixture.local');
            if (!pathname.endsWith('/edit-lease/hold')) return;
            holderConnections.set(pathname, connection);
            connection.once('close', () => {
              if (holderConnections.get(pathname) === connection) holderConnections.delete(pathname);
            });
            let pending = '';
            response.on('data', chunk => {
              pending += chunk.toString();
              const frames = pending.split(/\r?\n\r?\n/);
              pending = frames.pop();
              for (const frame of frames) {
                if (frame.split(/\r?\n/).includes('event: renewed')) holderFrames.emit(pathname);
              }
            });
          });
        },
      },
    },
  },
  define: Object.fromEntries(Object.entries({
    VITE_API_URL: '/api', VITE_CORE_API_URL: '/api', VITE_AI_EDITOR_ENDPOINT: '/api/ai-editor/chat',
    VITE_AI_RETRIEVAL_ENDPOINT: '/unused-retrieval',
  }).map(([key, value]) => ['import.meta.env.' + key, JSON.stringify(value)])),
});
const ownerName = 'Fixture Editor';
const ownerUsername = 'leaseowner';
const ownerPermissionControl = `[role="combobox"][aria-label="${ownerUsername} 的文档权限"]`;
const originalText = 'Original document';
const ownerText = `${originalText} updated by owner`;
const finalText = `${ownerText} updated by admin`;
const rich = '.ProseMirror #body';
const raw = '.html-editor__code.html-editor__pane--active .cm-content';
const save = 'wt-button[title="Save HTML"][aria-disabled="false"]';
const assistant = 'aside[aria-label="AI document assistant"]';
const composer = `${assistant} [data-testid="ai-editor-instruction"]`;
const assistantReply = `${assistant} .ai-edit-assistant__message--assistant`;
const ownerHistory = 'Owner-only transcript fixture.';
const instruction = 'What is in this document?';
const reply = 'The shared editing assistant replied.';
let backend, browser, studioProvider;

async function waitForAssistantReply(page, expected) {
  await page.waitForFunction((selector, text) => [...document.querySelectorAll(selector)]
    .some(message => message.textContent.includes(text)), {}, assistantReply, expected);
}

async function appendText(page, text) {
  await page.bringToFront();
  await page.click(rich);
  await page.keyboard.press('End');
  await page.keyboard.type(text);
}

async function refocus(page) {
  await page.bringToFront();
  // Headless shell does not consistently emit focus events across browser contexts.
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
}

async function appendAndSave(page, text, endpoint) {
  await appendText(page, text);
  const saved = page.waitForResponse(response => response.request().method() === 'PUT'
    && new URL(response.url()).pathname === endpoint);
  await page.locator(save).click();
  const response = await saved;
  assert.equal(response.status(), 200, await response.text());
  await page.waitForSelector(save);
}

async function assertPrivateReviewReadOnly(page, expectedText) {
  await page.waitForSelector('.document-edit-presence__status--viewing, .document-edit-presence__status--locked');
  await page.waitForSelector('.ProseMirror[contenteditable="false"] #body', { visible: true });
  await page.click(rich);
  await page.keyboard.press('End');
  await page.keyboard.type(' forbidden edit');
  assert.equal(await page.$eval(rich, element => element.textContent), expectedText);
  assert.equal(await page.$(save), null, 'A read-only account cannot save its own review');
  assert.equal(await page.$(composer), null, 'A read-only account cannot use the editing assistant');
}

async function changeDocumentPermission(page, userId, permission) {
  await page.bringToFront();
  await page.locator(ownerPermissionControl).click();
  const label = permission === 'edit' ? '可编辑' : '只读';
  const option = await page.waitForFunction(text => [...document.querySelectorAll(
    '.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option',
  )].find(element => element.textContent.trim() === text), {}, label);
  try {
    const [response] = await Promise.all([
      page.waitForResponse(reply => reply.request().method() === 'PATCH'
        && new URL(reply.url()).pathname === `/api/auth/users/${userId}`),
      option.asElement().asLocator().click(),
    ]);
    assert.equal(response.status(), 200, await response.text());
    assert.deepEqual(JSON.parse(response.request().postData()), { documentPermission: permission });
    assert.equal((await response.json()).user.documentPermission, permission);
  } finally {
    await option.dispose();
  }
  await page.waitForFunction((selector, text) => document.querySelector(selector)?.closest('.ant-select')
    ?.querySelector('.ant-select-selection-item')?.textContent === text, {}, ownerPermissionControl, label);
  await page.waitForFunction(() => [...document.querySelectorAll('wt-notification')].some(notice =>
    notice.type === 'success' && notice.message === '文档权限已更新。'));
}

try {
  await vite.listen();
  const origin = new URL(vite.resolvedUrls.local[0]).origin;
  const providerRequests = [];
  studioProvider = await startCoreFixture((request, response) => {
    providerRequests.push(request);
    const payload = request.requestMode === 'scope-resolution'
      ? { kind: 'scope-resolution', scope: 'document', summary: 'Use the current document.' }
      : { kind: 'message', message: reply };
    response.end(JSON.stringify({ type: 'result', payload }) + '\n');
  });
  backend = await startLunarApiFixture({ origin, port: apiPort, providerUrl: studioProvider.url });
  assert.equal(backend.user.role, 'admin');
  assert.equal(backend.user.documentPermission, 'edit');
  browser = await puppeteer.launch({ headless: 'shell', timeout: 120000 });
  const ownerContext = await browser.createBrowserContext();
  const [owner, admin] = await Promise.all([ownerContext.newPage(), browser.newPage()]);
  const errors = [];
  for (const page of [owner, admin]) {
    page.setDefaultTimeout(30000);
    page.setDefaultNavigationTimeout(120000);
    await page.setViewport({ width: 1500, height: 1000 });
    page.on('pageerror', error => errors.push(error.message));
  }
  await admin.evaluateOnNewDocument(() => {
    function suppressFocusCheck(event) {
      if (window.__suppressFocusCheck) event.stopImmediatePropagation();
    }
    window.addEventListener('focus', suppressFocusCheck, true);
    document.addEventListener('visibilitychange', suppressFocusCheck, true);
  });
  await backend.authenticatePage(admin);
  await owner.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  const { privateId, sharedId, ownerId } = await owner.evaluate(async (username, displayName, text, privateReply) => {
    async function json(path, init) {
      const response = await fetch(path, { credentials: 'include', ...init });
      if (!response.ok) throw Error(`${path} returned ${response.status}: ${await response.text()}`);
      return response.json();
    }
    const { user } = await json('/api/auth/register', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username, displayName, password: 'Browser lease owner password 123!' }),
    });
    if (user.role !== 'member') throw Error(`Expected document owner to be a member, received ${user.role}`);
    if (user.documentPermission !== 'read') throw Error(`Expected a new member to have read access, received ${user.documentPermission}`);
    const files = new FormData();
    const htmlFile = new Blob([`<!doctype html><html><body><p id="body">${text}</p></body></html>`], { type: 'text/html' });
    files.append('document_type', 'law');
    files.append('files', new Blob(['%PDF-1.4\n%%EOF'], { type: 'application/pdf' }), 'lease-fixture.pdf');
    files.append('files', htmlFile, 'lease-fixture.html');
    const uploaded = await json('/api/library/files', { method: 'POST', body: files });
    const { items } = uploaded;
    const html = items.find(item => item.fileType === 'text/html');
    const pdf = items.find(item => item.fileType === 'application/pdf');
    if (items.length !== 2 || !html || !pdf || html.id === pdf.id) {
      throw Error(`Expected independent PDF and HTML rows, received ${JSON.stringify(uploaded)}`);
    }
    const listing = await json('/api/library?title=lease-fixture');
    if (!listing.items.some(item => item.id === html.id)) throw Error('The HTML upload ID changed in the listing');
    const { item } = await json('/api/library/items/' + html.id);
    if (item.id !== html.id || !item.htmlDocumentId || Object.hasOwn(item, 'files')) {
      throw Error('Expected the same HTML to have a private document identity immediately after upload');
    }
    await json(`/api/html-documents/${item.htmlDocumentId}/chat-messages/owner-history-fixture`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role: 'assistant', content: privateReply }),
    });
    return { sharedId: item.id, privateId: item.htmlDocumentId, ownerId: user.id };
  }, ownerUsername, ownerName, originalText, ownerHistory);
  assert.match(sharedId, /^[0-9a-f]{12}$/);
  assert.ok(privateId);
  const privateUrl = `${origin}/human-loop/${privateId}`;

  console.log('Document permissions: a newly registered member can read their own and shared documents');
  await owner.goto(privateUrl, { waitUntil: 'domcontentloaded' });
  await assertPrivateReviewReadOnly(owner, originalText);
  const foreignFiles = new FormData();
  foreignFiles.append('document_type', 'law');
  foreignFiles.append('files', new Blob(['<html><body><p id="body">Administrator document.</p></body></html>'], { type: 'text/html' }), 'permission-preview.html');
  const foreignUpload = await backend.fetch('/api/library/files', { method: 'POST', body: foreignFiles });
  assert.equal(foreignUpload.status, 201, await foreignUpload.clone().text());
  const [foreignItem] = (await foreignUpload.json()).items;
  const foreignUrl = `${origin}/human-loop/${foreignItem.id}`;
  await owner.goto(`${origin}/files-center`, { waitUntil: 'domcontentloaded' });
  const foreignRow = `.ant-table-row[data-row-key="${foreignItem.id}"]`;
  const previewAction = `${foreignRow} wt-button[aria-label="人工审核"]`;
  const editAction = `${foreignRow} wt-button[aria-label="编辑文档"]`;
  await owner.waitForSelector(previewAction, { visible: true });
  assert.equal(await owner.$(editAction), null);
  const dataBankPageStart = await owner.evaluate(() => performance.timeOrigin);
  const [foreignEditorTarget] = await Promise.all([
    ownerContext.waitForTarget(target => target.type() === 'page' && target.url() === foreignUrl),
    owner.locator(previewAction).click(),
  ]);
  const foreignEditor = await foreignEditorTarget.page();
  assert.ok(foreignEditor);
  foreignEditor.on('pageerror', error => errors.push(error.message));
  await foreignEditor.setViewport({ width: 1500, height: 1000 });
  const sharedPreview = '.library-material-review .ProseMirror[contenteditable="false"]';
  await foreignEditor.waitForSelector(sharedPreview, { visible: true });
  assert.match(await foreignEditor.$eval(sharedPreview, element => element.textContent), /Administrator document\./);
  assert.equal(await foreignEditor.$(save), null);
  assert.equal(await foreignEditor.$(composer), null);
  const foreignPageStart = await foreignEditor.evaluate(() => performance.timeOrigin);

  console.log('Document permissions: Users shows a restart warning for an older API');
  const currentUsers = await backend.fetch('/api/auth/users');
  assert.equal(currentUsers.status, 200);
  const { items: accounts } = await currentUsers.json();
  const legacyUsers = { items: accounts.map(({ documentPermission, ...account }) => account) };
  assert.ok(accounts.some(account => account.id === ownerId && account.documentPermission === 'read'));
  const legacyTab = await browser.newPage();
  await legacyTab.setViewport({ width: 1500, height: 1000 });
  legacyTab.on('pageerror', error => errors.push(error.message));
  let legacyPermissionWrites = 0;
  await legacyTab.setRequestInterception(true);
  legacyTab.on('request', request => {
    const url = new URL(request.url());
    if (url.origin === origin && request.method() === 'GET' && url.pathname === '/api/auth/users') {
      return void request.respond({ status: 200, contentType: 'application/json', body: JSON.stringify(legacyUsers) });
    }
    if (url.origin === origin && request.method() === 'PATCH' && url.pathname === `/api/auth/users/${ownerId}`) {
      legacyPermissionWrites++;
      return void request.respond({ status: 400 });
    }
    void request.continue();
  });
  await legacyTab.goto(`${origin}/users`, { waitUntil: 'domcontentloaded' });
  const warning = '.user-management-page .ant-alert-warning';
  await legacyTab.waitForSelector(warning, { visible: true });
  assert.match(await legacyTab.$eval(warning, alert => alert.textContent), /当前 Lunar API 使用旧版用户管理接口。请重启服务后刷新页面，再设置文档权限。/);
  const pendingPermission = `tr[data-row-key="${ownerId}"] .ant-tag`;
  assert.ok((await legacyTab.$$eval(pendingPermission, tags => tags.map(tag => tag.textContent))).includes('待更新'));
  assert.equal(await legacyTab.$(ownerPermissionControl), null);
  assert.equal(legacyPermissionWrites, 0);
  await legacyTab.close();

  console.log('Document permissions: a Users grant updates the member’s open Data Bank');
  await admin.goto(`${origin}/users`, { waitUntil: 'domcontentloaded' });
  await changeDocumentPermission(admin, ownerId, 'edit');
  assert.equal(await admin.$(warning), null);
  const [profile] = await Promise.all([
    owner.waitForResponse(response => response.request().method() === 'GET' && new URL(response.url()).pathname === '/api/auth/me'),
    refocus(owner),
  ]);
  assert.equal((await profile.json()).user.documentPermission, 'edit');
  await owner.waitForSelector(editAction, { visible: true });
  assert.equal(new URL(owner.url()).pathname, '/files-center');
  assert.equal(await owner.evaluate(() => performance.timeOrigin), dataBankPageStart);
  assert.equal(await owner.$(previewAction), null);
  await owner.locator(`${foreignRow} wt-button[aria-label="更多操作"]`).click();
  const foreignActions = `#library-actions-${foreignItem.id} [role="menuitem"]`;
  await owner.waitForSelector(foreignActions, { visible: true });
  assert.deepEqual(await owner.$$eval(foreignActions, items => items.map(item => item.textContent.trim())),
    ['下载'], 'Editing a shared document does not grant rename or delete permission');
  await owner.keyboard.press('Escape');
  await owner.waitForSelector(foreignActions, { hidden: true });

  console.log('Document permissions: the open shared preview becomes editable after the grant');
  await refocus(foreignEditor);
  await foreignEditor.waitForSelector('.ProseMirror[contenteditable="true"] #body', { visible: true });
  assert.equal(await foreignEditor.evaluate(() => performance.timeOrigin), foreignPageStart);
  assert.equal(await foreignEditor.$eval(rich, element => element.textContent), 'Administrator document.');
  const foreignReviewId = new URL(foreignEditor.url()).pathname.split('/').at(-1);
  assert.match(foreignReviewId, /^[0-9a-f]{12}$/);
  const foreignSaveStartedAt = Date.now();
  await appendAndSave(foreignEditor, ' edited by a granted member', `/api/library/items/${foreignReviewId}/html`);
  const foreignSaved = await backend.fetch(`/api/library/items/${foreignReviewId}`);
  assert.equal(foreignSaved.status, 200);
  const { content: foreignSavedHtml, item: foreignSavedItem } = await foreignSaved.json();
  assert.match(foreignSavedHtml, /Administrator document\. edited by a granted member/);
  assert.equal(foreignSavedItem.lastModifiedBy, ownerUsername);
  assert.equal(foreignSavedItem.uploaderName, foreignItem.uploaderName);
  assert.notEqual(foreignSavedItem.lastModifiedBy, foreignSavedItem.uploaderName);
  const modifiedAt = Date.parse(foreignSavedItem.lastModifiedAt);
  assert.ok(Number.isFinite(modifiedAt));
  assert.ok(modifiedAt >= foreignSaveStartedAt - 1000 && modifiedAt <= Date.now() + 1000,
    'Last Modified records the save time');

  console.log('Human Loop editing: the app close button waits for lease release before closing');
  await admin.goto(`${origin}/human-loop/${foreignReviewId}`, { waitUntil: 'domcontentloaded' });
  await admin.waitForSelector('.document-edit-presence__status--locked');
  await refocus(foreignEditor);
  const closeClient = await foreignEditor.createCDPSession();
  // Pause delivery of the real API response, so closing early cannot pass the test.
  await closeClient.send('Fetch.enable', { patterns: [{ urlPattern: '*/edit-lease/release', requestStage: 'Response' }] });
  const [[release]] = await Promise.all([
    once(closeClient, 'Fetch.requestPaused', { signal: AbortSignal.timeout(5000) }),
    foreignEditor.locator('button[aria-label="Close document"]').click(),
  ]);
  assert.equal(release.request.method, 'POST');
  assert.equal(new URL(release.request.url).pathname, `/api/library/items/${foreignReviewId}/edit-lease/release`);
  assert.equal(release.responseStatusCode, 204);
  assert.equal(await foreignEditor.evaluate(() => window.closed), false,
    'The editor stays open until the release response reaches it');
  await Promise.all([
    once(foreignEditor, 'close', { signal: AbortSignal.timeout(5000) }),
    closeClient.send('Fetch.continueResponse', { requestId: release.requestId }),
  ]);
  await refocus(admin);
  await admin.waitForSelector('.ProseMirror[contenteditable="true"] #body', { signal: AbortSignal.timeout(5000) });
  assert.equal(await admin.$eval(rich, element => element.textContent), 'Administrator document. edited by a granted member');

  const privateLeasePath = `/api/html-documents/${privateId}/edit-lease`;
  const holdPath = `${privateLeasePath}/hold`;
  let ownerChecks = 0;
  let ownerStreams = 0;
  owner.on('request', request => {
    if (request.method() !== 'POST') return;
    const { pathname } = new URL(request.url());
    if (pathname === privateLeasePath) ownerChecks++;
    if (pathname === holdPath) ownerStreams++;
  });
  const [hold] = await Promise.all([
    owner.waitForResponse(response => response.request().method() === 'POST' && new URL(response.url()).pathname === holdPath),
    owner.goto(privateUrl, { waitUntil: 'domcontentloaded' }),
  ]);
  assert.equal(hold.status(), 200);
  assert.match(hold.headers()['content-type'], /^text\/event-stream\b/);
  await owner.waitForSelector('.ProseMirror[contenteditable="true"] #body');
  await owner.waitForSelector(`${composer}:not(:disabled)`, { visible: true });
  await waitForAssistantReply(owner, ownerHistory);

  console.log('Human Loop editing: the shared admin route respects the owner’s private workspace lease');
  const sharedLeasePath = `/api/library/items/${sharedId}/edit-lease`;
  const sharedHoldPath = `${sharedLeasePath}/hold`;
  const client = await admin.createCDPSession();
  const stream = new EventEmitter();
  const adminHistoryRequests = [];
  let streamRequest;
  let waiterChecks = 0;
  client.on('Network.requestWillBeSent', ({ request, requestId }) => {
    const { pathname } = new URL(request.url);
    if (pathname === `${sharedLeasePath}/events`) streamRequest = requestId;
    if (pathname === sharedLeasePath && request.method === 'POST') waiterChecks++;
    if (pathname.startsWith('/api/ai-editor/documents/') || /^\/api\/html-documents\/[^/]+\/chat-messages\b/.test(pathname)) {
      adminHistoryRequests.push(pathname);
    }
  });
  client.on('Network.eventSourceMessageReceived', ({ requestId, eventName, data }) => {
    if (requestId === streamRequest) stream.emit(eventName, data);
  });
  client.on('Network.loadingFailed', ({ requestId, canceled }) => {
    if (requestId === streamRequest && canceled) stream.emit('cancelled');
  });
  await client.send('Network.enable');
  const [[ready]] = await Promise.all([
    once(stream, 'ready', { signal: AbortSignal.timeout(30000) }),
    admin.goto(`${origin}/human-loop/${sharedId}`, { waitUntil: 'domcontentloaded' }),
  ]);
  assert.equal(JSON.parse(ready).tracksExpiry, true);
  const locked = '.document-page__header-controls .document-edit-presence__status--locked';
  await admin.waitForSelector(`${locked} .document-edit-presence__avatar`, { visible: true });
  assert.match(await admin.$eval(locked, status => status.textContent), /Fixture Editor.*正在编辑.*只读/);
  assert.equal(await admin.$eval(`${locked} .document-edit-presence__avatar`, avatar => avatar.textContent), 'F');
  assert.match(await admin.$eval(assistant, panel => panel.textContent), /取得编辑权后可使用 AI 助手/);
  assert.equal(await admin.$(composer), null, 'The assistant composer is unavailable while another person edits');
  await admin.waitForSelector('.ProseMirror[contenteditable="false"] #body');
  await admin.waitForSelector('wt-button[title="Save is unavailable"][aria-disabled="true"]');
  await admin.click(rich);
  await admin.keyboard.press('End');
  await admin.keyboard.type(' forbidden edit');
  assert.equal(await admin.$eval(rich, element => element.textContent), originalText);
  await admin.locator('::-p-text(Raw Editor)').click();
  await admin.waitForSelector(raw);
  assert.equal(await admin.$eval(raw, element => element.isContentEditable), false);
  await admin.waitForSelector('#document-editor-view-tabs[aria-disabled="false"]');
  await admin.focus('#document-editor-view-tabs');
  await admin.keyboard.press('Home');
  await admin.waitForSelector('.html-editor__lunar.html-editor__pane--active .ProseMirror #body');

  console.log('Human Loop editing: the holder renews over a single stream and the waiter stays locked without polling');
  await admin.bringToFront();
  const checksBeforeIdle = waiterChecks;
  assert.ok(checksBeforeIdle > 0, 'The waiting tab initially checks the edit lease');
  await Promise.all([
    once(holderFrames, holdPath, { signal: AbortSignal.timeout(20000) }),
    // Span a complete 10-second fallback interval with both streams connected.
    delay(12000),
  ]);
  assert.equal(ownerChecks, 1, 'The holder only sends the initial acquisition POST');
  assert.equal(ownerStreams, 1, 'The holder renews through a single stream');
  assert.equal(waiterChecks, checksBeforeIdle, 'The connected waiting tab must not poll the lease');
  await admin.waitForSelector(locked);

  console.log('Human Loop editing: background presence frees its connection and resumes on return');
  const previousStream = streamRequest;
  await Promise.all([
    once(stream, 'cancelled', { signal: AbortSignal.timeout(5000) }),
    admin.evaluate(() => {
      // Headless shell does not consistently expose visibility transitions across contexts.
      Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'hidden' });
      document.dispatchEvent(new Event('visibilitychange'));
    }),
  ]);
  assert.ok(holderConnections.has(holdPath), 'The background waiter must not affect the editor hold');
  const checksBeforeResume = waiterChecks;
  await Promise.all([
    once(stream, 'ready', { signal: AbortSignal.timeout(5000) }),
    admin.waitForResponse(response => response.request().method() === 'POST'
      && new URL(response.url()).pathname === sharedLeasePath),
    admin.evaluate(() => {
      Object.defineProperty(document, 'visibilityState', { configurable: true, value: 'visible' });
      document.dispatchEvent(new Event('visibilitychange'));
    }),
  ]);
  assert.notEqual(streamRequest, previousStream);
  assert.ok(waiterChecks > checksBeforeResume, 'A returning waiter checks current ownership');
  await admin.waitForSelector(locked);

  console.log('Human Loop editing: closing the browser tab streams the release and transfers the latest saved document');
  await appendAndSave(owner, ' updated by owner', `/api/html-documents/${privateId}/html`);
  await admin.evaluate(() => { window.__suppressFocusCheck = true; });
  const deadline = AbortSignal.timeout(5000);
  const closingAt = performance.now();
  const [nextHold] = await Promise.all([
    admin.waitForResponse(response => response.request().method() === 'POST' && new URL(response.url()).pathname === sharedHoldPath,
      { signal: deadline }),
    once(stream, 'change', { signal: deadline }),
    once(owner, 'close', { signal: deadline }),
    admin.waitForSelector('.ProseMirror[contenteditable="true"] #body', { signal: deadline }),
    owner.close({ runBeforeUnload: true }),
  ]);
  console.log(`Browser tab close handed off editing in ${Math.round(performance.now() - closingAt)}ms.`);
  assert.equal(nextHold.status(), 200);
  await admin.evaluate(() => { Reflect.deleteProperty(document, 'visibilityState'); });
  assert.equal(await admin.$eval(rich, element => element.textContent), ownerText);
  assert.equal(await admin.$('.document-page__header-controls .document-edit-presence'), null);
  await appendAndSave(admin, ' updated by admin', `/api/library/items/${sharedId}/html`);
  const shared = await backend.fetch(`/api/library/items/${sharedId}`);
  assert.ok(shared.ok);
  assert.ok((await shared.json()).content.includes(finalText));

  console.log('Human Loop editing: the new editor can use the Assistant without the owner’s private chat history');
  const input = await admin.waitForSelector(`${composer}:not(:disabled)`, { visible: true });
  const chatResponses = [];
  admin.on('response', response => {
    if (response.request().method() === 'POST' && new URL(response.url()).pathname === '/api/ai-editor/chat') {
      chatResponses.push(response);
    }
  });
  await input.click();
  await input.type(instruction);
  await admin.keyboard.press('Enter');
  await waitForAssistantReply(admin, reply);
  assert.equal(chatResponses.length, 2);
  for (const chat of chatResponses) {
    assert.equal(chat.status(), 200);
    assert.equal(chat.request().headers()['x-chat-turn-id'], undefined);
    const sent = JSON.parse(chat.request().postData());
    assert.equal(sent.documentId, sharedId);
    assert.deepEqual(sent.conversation.exchanges, []);
  }
  const runIds = chatResponses.map(response => response.headers()['x-agent-run-id']);
  assert.ok(runIds.every(Boolean));
  assert.notEqual(runIds[0], runIds[1]);
  assert.equal(await admin.$eval(assistant, (panel, text) => panel.textContent.includes(text), ownerHistory), false);
  assert.deepEqual(adminHistoryRequests, []);
  assert.equal(providerRequests.length, 2);
  assert.equal(providerRequests[0].requestMode, 'scope-resolution');
  assert.ok(providerRequests.every(request => request.instruction === instruction));
  assert.ok(JSON.stringify(providerRequests[1].context).includes(ownerText));
  assert.equal(JSON.stringify(providerRequests).includes(ownerHistory), false);
  studioProvider.check();

  console.log('Human Loop editing: an interrupted holder stream falls back to a short renewal');
  const connection = holderConnections.get(sharedHoldPath);
  assert.ok(connection, 'The new editor opened the shared hold stream');
  const fallback = admin.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'POST' && url.pathname === sharedLeasePath
      && url.searchParams.get('renew_only') === 'true';
  }, { timeout: 17000 });
  connection.destroy();
  const renewal = await fallback;
  assert.equal(renewal.status(), 200);
  assert.equal((await renewal.json()).acquired, true);
  await admin.waitForSelector(save);

  console.log('Document permissions: revoking an active member keeps their draft visible and locks the open editor');
  await admin.goto(`${origin}/users`, { waitUntil: 'domcontentloaded' });
  const returningOwner = await ownerContext.newPage();
  await returningOwner.setViewport({ width: 1500, height: 1000 });
  returningOwner.on('pageerror', error => errors.push(error.message));
  returningOwner.on('dialog', dialog => {
    if (dialog.type() === 'beforeunload') void dialog.accept();
    else { errors.push(`Unexpected dialog: ${dialog.message()}`); void dialog.dismiss(); }
  });
  const [memberHold] = await Promise.all([
    returningOwner.waitForResponse(response => response.request().method() === 'POST'
      && new URL(response.url()).pathname === holdPath),
    returningOwner.goto(privateUrl, { waitUntil: 'domcontentloaded' }),
  ]);
  assert.equal(memberHold.status(), 200);
  await returningOwner.waitForSelector(save, { visible: true });
  const unsavedMarker = ' with an unsaved draft';
  await appendText(returningOwner, unsavedMarker);
  await returningOwner.waitForFunction(() => document.querySelector('[aria-label="文档保存状态"]')?.textContent === '未保存');
  await changeDocumentPermission(admin, ownerId, 'read');
  await assertPrivateReviewReadOnly(returningOwner, finalText + unsavedMarker);
  assert.equal(returningOwner.url(), privateUrl);
  await returningOwner.reload({ waitUntil: 'domcontentloaded' });
  await assertPrivateReviewReadOnly(returningOwner, finalText);
  const readOnlyForeignItem = await returningOwner.evaluate(async id => {
    const response = await fetch(`/api/library/items/${id}`, { credentials: 'include' });
    if (!response.ok) throw new Error(`Shared material returned ${response.status}`);
    return (await response.json()).item;
  }, foreignReviewId);
  assert.equal(readOnlyForeignItem.canEdit, false);
  assert.equal(readOnlyForeignItem.lastModifiedAt, foreignSavedItem.lastModifiedAt);
  assert.equal(readOnlyForeignItem.lastModifiedBy, foreignSavedItem.lastModifiedBy);

  console.log('Account passwords: Users rejects a short reset and revokes the member session after a valid reset');
  const passwordInput = '#edit-account-new-password';
  const saveAccount = '#auth-save-display-name';
  const resetPassword = 'A7b9xZ';
  const changes = [];
  admin.on('request', request => {
    if (request.method() === 'PATCH' && new URL(request.url()).pathname === `/api/auth/users/${ownerId}`) changes.push(request);
  });
  await admin.bringToFront();
  await admin.locator(`tr[data-row-key="${ownerId}"] [aria-label="编辑账号"]`).click();
  await admin.waitForSelector(passwordInput, { visible: true });
  assert.equal(await admin.$eval(passwordInput, input => input.value), '');
  await admin.locator(passwordInput).fill(resetPassword.slice(0, 5));
  await admin.locator(saveAccount).click();
  await admin.waitForFunction(() => document.querySelector('.ant-modal-content [role="alert"]')
    ?.textContent.includes('密码需为 6–128 个字符'));
  assert.equal(changes.length, 0);
  await admin.locator(passwordInput).fill(resetPassword);
  const [reset] = await Promise.all([
    admin.waitForResponse(response => response.request().method() === 'PATCH'
      && new URL(response.url()).pathname === `/api/auth/users/${ownerId}`),
    admin.locator(saveAccount).click(),
  ]);
  assert.equal(reset.status(), 200, await reset.text());
  assert.equal(changes.length, 1);
  const resetPayload = JSON.parse(reset.request().postData());
  assert.deepEqual(Object.keys(resetPayload), ['newPassword']);
  assert.ok(resetPayload.newPassword === resetPassword);
  await admin.waitForSelector(passwordInput, { hidden: true });

  await returningOwner.reload({ waitUntil: 'domcontentloaded' });
  await returningOwner.waitForSelector('#auth-username', { visible: true });
  await returningOwner.bringToFront();
  for (const [selector, value] of [['#auth-username', ownerUsername], ['#auth-password', resetPassword]]) {
    await returningOwner.locator(selector).click();
    await returningOwner.keyboard.down('Control');
    await returningOwner.keyboard.press('a');
    await returningOwner.keyboard.up('Control');
    await returningOwner.keyboard.type(value);
  }
  const [login] = await Promise.all([
    returningOwner.waitForResponse(response => response.request().method() === 'POST'
      && new URL(response.url()).pathname === '/api/auth/login'),
    returningOwner.locator('#auth-submit[aria-disabled="false"]').click(),
  ]);
  const credentials = JSON.parse(login.request().postData());
  assert.ok(credentials.username === ownerUsername && credentials.password === resetPassword,
    'The form submits the reset credentials');
  assert.equal(login.status(), 200, await login.text());
  await assertPrivateReviewReadOnly(returningOwner, finalText);
  assert.deepEqual(errors, []);
  console.log('Human Loop concurrent editing browser checks passed.');
} finally {
  await browser?.close();
  await backend?.cleanup();
  await studioProvider?.close();
  await vite.close();
}
