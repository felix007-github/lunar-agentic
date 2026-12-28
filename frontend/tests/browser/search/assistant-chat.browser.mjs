import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { setTimeout as delay } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer';
import { freeFixturePort, startLunarApiFixture, stopFixtureProcess } from '../fixtures/lunar-api-fixture.mjs';
import { viteFixtureArgs } from '../fixtures/vite.fixture.mjs';

const app = fileURLToPath(new URL('../../../', import.meta.url));
const apiPort = await freeFixturePort();
const uiPort = await freeFixturePort();
const ui = 'http://127.0.0.1:' + uiPort;
const excerpt = '双方对软件交付是否达到验收标准有分歧。';

let browser;
let backend;
let frontend;
let frontendLogs = '';
const navigation = [];
const errors = [];

async function startFrontend() {
  frontend = spawn(process.execPath, viteFixtureArgs('assistant-chat'), {
    cwd: app,
    env: {
      ...process.env,
      LUNAR_API_PORT: String(apiPort),
      LUNAR_FRONTEND_PORT: String(uiPort),
    },
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  frontend.stdout.on('data', chunk => { frontendLogs += chunk; });
  frontend.stderr.on('data', chunk => { frontendLogs += chunk; });
  let launchError;
  frontend.on('error', error => { launchError = error; });

  for (let attempt = 0; attempt < 100; attempt++) {
    if (launchError) throw launchError;
    if (frontend.exitCode !== null) break;
    const response = await fetch(ui).catch(() => null);
    if (response?.ok) return;
    await delay(100);
  }
  throw Error('Assistant frontend did not start: ' + frontendLogs);
}

try {
  backend = await startLunarApiFixture({ mode: 'stream', origin: ui, port: apiPort });
  const material = new FormData();
  const html = `<h1>软件实施案例</h1><p>栖原软件工作室承接了软件开发。</p><p>${excerpt}</p>`;
  material.set('document_type', 'case');
  material.append('files', new Blob([html], { type: 'text/html' }), '软件实施案例.html');
  const uploaded = await backend.fetch('/api/library/files', { method: 'POST', body: material });
  assert.equal(uploaded.status, 201);
  const [item] = (await uploaded.json()).items;

  await startFrontend();
  browser = await puppeteer.launch({ headless: true, protocolTimeout: 30000 });
  const page = await browser.newPage();
  await backend.authenticatePage(page);
  page.on('pageerror', error => { errors.push(error.message); });
  page.on('requestfailed', request => navigation.push({ url: request.url(), failure: request.failure() }));
  page.on('framenavigated', frame => {
    if (frame === page.mainFrame()) navigation.push({ url: frame.url() });
  });
  page.setDefaultTimeout(30000);
  page.setDefaultNavigationTimeout(120000);
  await page.setViewport({ width: 1440, height: 1000 });

  const apiWrites = [];
  const chatRequests = [];
  const completionReads = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (request.method() === 'GET' && path.startsWith('/api/legal/chat/requests/')) {
      completionReads.push(path);
    }
    // Opening the picker with the keyboard can renew the login session.
    if (path === '/api/auth/session/renew') return;
    if (request.method() === 'POST' && path === '/api/legal/chat') {
      chatRequests.push(JSON.parse(request.postData()));
    }
    if (path.startsWith('/api/') && ['POST', 'PUT', 'PATCH', 'DELETE'].includes(request.method())) {
      apiWrites.push(`${request.method()} ${path}`);
    }
  });

  await page.goto(ui + '/assistant', { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  assert.ok(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--wt-color-primary').trim()));
  assert.equal(await page.$('.composer-wrap button:not(.composer-tools-menu__trigger)'), null);
  assert.equal(await page.$eval('#send', element => element.tagName), 'WT-BUTTON');
  assert.ok(await page.$('.composer-wrap button.composer-tools-menu__trigger[aria-haspopup="menu"]'));
  assert.equal(await page.$eval('.welcome h2', element => element.textContent.trim()), '文档问答');
  assert.equal(await page.$('.suggestions'), null);

  const welcomeUpload = 'wt-button#assistant-welcome-upload[aria-disabled="false"]';
  await page.waitForSelector(welcomeUpload);
  assert.equal(await page.$eval(welcomeUpload, element => element.textContent.trim()), '上传 HTML');
  const writesBeforePicker = apiWrites.length;
  await page.focus(welcomeUpload);
  const [chooser] = await Promise.all([page.waitForFileChooser(), page.keyboard.press('Space')]);
  await chooser.cancel();
  assert.equal(await page.$eval('.citation-file-input', input => input.files.length), 0);
  assert.deepEqual(apiWrites.slice(writesBeforePicker), [], 'Canceling the file chooser leaves data unchanged');

  await page.type('#message', '你好');
  await page.focus('#send');
  await page.keyboard.press('Enter');

  const preview = await page.waitForFunction(() => {
    const content = document.querySelector('.assistant.streaming .message-content')?.textContent;
    if (!content?.includes('你好')) return null;
    return {
      length: content.length,
      validated: Boolean(document.querySelector('[data-request-id]')),
      status: document.querySelector('.stream-status')?.textContent,
      sendDisabled: document.querySelector('#send')?.disabled,
    };
  });
  const previewState = await preview.jsonValue();
  assert.equal(previewState.validated, false, 'Preview arrives before validated result');
  assert.match(previewState.status, /待校验/);
  assert.equal(previewState.sendDisabled, true);
  await page.waitForFunction(length => (
    document.querySelector('.assistant.streaming .message-content')?.textContent.length > length + 5
  ), {}, previewState.length);

  await page.waitForSelector('[data-request-id]');
  await page.waitForFunction(() => document.querySelector('#message')?.disabled === false);
  assert.equal(await page.$eval('.message.assistant', node => node.getAttribute('aria-label')), '助手回复');
  assert.equal(await page.$('.message-meta strong'), null);
  assert.equal(await page.$('.stream-status'), null);
  const greeting = await page.$eval('.assistant .message-content', node => node.textContent);
  assert.match(greeting, /你好，可以直接告诉我需要检索什么资料/);
  assert.equal(Object.hasOwn(chatRequests.at(-1), 'libraryItemId'), false);
  assert.deepEqual(completionReads, [], 'The verified completion can render without rereading history');
  const timing = await page.$eval('#status', node => ({
    answerRequestMs: node.dataset.answerRequestMs,
    answerStreamMs: node.dataset.answerStreamMs,
    answerDisplayMs: node.dataset.answerDisplayMs,
    createAwaitMs: node.dataset.answerCreateAwaitMs,
    createFetchMs: node.dataset.answerCreateFetchMs,
    createQueueMs: node.dataset.answerCreateNetworkQueueMs,
    createTtfbMs: node.dataset.answerCreateTtfbMs,
    createFetchEpochMs: node.dataset.answerCreateFetchEpochMs,
    createRequestEpochMs: node.dataset.answerCreateRequestEpochMs,
    createResponseEpochMs: node.dataset.answerCreateResponseEpochMs,
    createEndEpochMs: node.dataset.answerCreateEndEpochMs,
  }));
  assert.ok(Number(timing.answerStreamMs) > 0, JSON.stringify(timing));
  assert.ok(Number(timing.answerDisplayMs) >= Number(timing.answerRequestMs) + Number(timing.answerStreamMs) - 1);
  assert.ok(Object.values(timing).every(value => Number.isFinite(Number(value))), JSON.stringify(timing));
  assert.ok(Number(timing.createAwaitMs) >= Number(timing.createFetchMs) - 1);
  assert.ok(Number(timing.createFetchMs) >= Number(timing.createQueueMs) + Number(timing.createTtfbMs) - 1);
  assert.ok(Number(timing.createFetchEpochMs) <= Number(timing.createRequestEpochMs));
  assert.ok(Number(timing.createRequestEpochMs) <= Number(timing.createResponseEpochMs));
  assert.ok(Number(timing.createResponseEpochMs) <= Number(timing.createEndEpochMs));

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('[data-request-id]');
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  assert.equal(await page.$eval('.assistant .message-content', node => node.textContent), greeting);

  await page.type('#message', '流式错误');
  await page.click('#send');
  await page.waitForFunction(() => document.querySelector('#status')?.textContent.includes('测试连接中断'));
  await page.waitForSelector('.assistant.failed');
  assert.doesNotMatch(await page.$eval('.assistant.failed .message-content', node => node.textContent), /尚未校验/);
  await page.waitForFunction(() => document.querySelector('#message')?.disabled === false);

  await page.type('#message', '栖原软件工作室，有和它相关的纠纷列出来');
  await page.click('#send');
  await page.waitForSelector('.library-match-link');
  const materialLink = await page.$eval('.library-match-link', link => link.getAttribute('href'));
  assert.match(materialLink, new RegExp(`^/human-loop/${item.id}#`));
  await page.waitForFunction(() => document.querySelector('#message')?.disabled === false);

  await page.type('#message', '具体是啥纠纷啊');
  await page.click('#send');
  await page.waitForSelector('.library-answer-citations a');
  const citation = await page.$eval('.library-answer-citations a', link => link.getAttribute('href'));
  assert.match(citation, new RegExp(`^/human-loop/${item.id}#.*citation=`));
  const requestId = await page.$$eval('.assistant.complete', messages => messages.at(-1).dataset.messageRequest);
  assert.ok(!completionReads.includes('/api/legal/chat/requests/' + encodeURIComponent(requestId)));

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.library-answer-citations a');
  assert.equal(await page.$eval('.library-answer-citations a', link => link.getAttribute('href')), citation);
  const historyResponse = await backend.fetch('/api/legal/chat/requests/' + encodeURIComponent(requestId));
  assert.equal(historyResponse.status, 200);
  const history = await historyResponse.json();
  const saved = history.messages.find(message => message.role === 'assistant' && message.requestId === requestId);
  assert.equal(saved?.status, 'complete');
  assert.equal(saved?.kind, 'library_document');
  assert.equal(saved.sources[0].itemId, item.id);
  assert.equal(saved.sources[0].text, excerpt);

  const duplicate = new FormData();
  duplicate.set('document_type', 'case');
  duplicate.append('files', new Blob([
    '<h1>软件实施案例</h1><p>验收证据：另一份资料中的软件验收标准。</p>',
  ], { type: 'text/html' }), '软件实施案例.html');
  const uploadedDuplicate = await backend.fetch('/api/library/files', { method: 'POST', body: duplicate });
  assert.equal(uploadedDuplicate.status, 201);
  const [otherItem] = (await uploadedDuplicate.json()).items;
  assert.notEqual(otherItem.id, item.id);
  assert.equal(otherItem.filename, item.filename);

  const removeScope = '.composer-wrap [aria-label="移除资料范围"]';
  const scopedCitationSelector = '.assistant.complete .message-content .library-citation';
  const scopedUrl = ui + '/assistant?' + new URLSearchParams({ libraryItemId: item.id });
  await page.goto(scopedUrl, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector(removeScope, { visible: true });
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  await page.waitForFunction(title => (
    document.querySelector('.composer-wrap [aria-label="资料范围"] [role="status"]')?.textContent === title
  ), {}, item.title || item.filename);
  assert.equal(await page.$('.message'), null, 'Opening a Data Bank item starts a fresh conversation');

  const scopedQuestion = `请核对本资料的验收证据，并留意同名资料 ${otherItem.id}`;
  await page.type('#message', scopedQuestion);
  const [scopedResponse] = await Promise.all([
    page.waitForResponse(response => new URL(response.url()).pathname === '/api/legal/chat'
      && response.request().method() === 'POST'),
    page.click('#send'),
  ]);
  assert.equal(scopedResponse.status(), 200);
  assert.match(scopedResponse.headers()['content-type'], /^text\/event-stream/);
  await page.waitForSelector(scopedCitationSelector);
  assert.equal(chatRequests.at(-1).message, scopedQuestion);
  assert.equal(chatRequests.at(-1).libraryItemId, item.id);
  const scopedCitation = await page.$eval(scopedCitationSelector, link => link.getAttribute('href'));
  assert.match(scopedCitation, new RegExp(`^/human-loop/${item.id}#.*citation=`));
  const scopedConversation = new URL(page.url()).searchParams.get('conversation');
  assert.ok(scopedConversation);

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector(removeScope, { visible: true });
  await page.waitForSelector(scopedCitationSelector);
  assert.equal(new URL(page.url()).searchParams.get('libraryItemId'), item.id);
  await page.click(removeScope);
  await page.waitForFunction(selector => !document.querySelector(selector), {}, removeScope);
  assert.equal(new URL(page.url()).searchParams.get('libraryItemId'), null);
  assert.equal(new URL(page.url()).searchParams.get('conversation'), scopedConversation);
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  await page.type('#message', '你好');
  await page.click('#send');
  await page.waitForFunction(() => {
    const replies = [...document.querySelectorAll('.assistant.complete .message-content')];
    return replies.length === 2 && replies.at(-1).textContent.includes('你好');
  });
  assert.equal(Object.hasOwn(chatRequests.at(-1), 'libraryItemId'), false);

  const cache = new URL('../../../.cache/search/', import.meta.url);
  mkdirSync(cache, { recursive: true });
  await page.screenshot({
    path: fileURLToPath(new URL('search-desktop.png', cache)), fullPage: true, waitForFonts: false,
  });
  assert.equal(await page.$('a[href^="/flows"]'), null);
  await page.setViewport({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);

  const missingItemId = '000000000000';
  assert.ok(![item.id, otherItem.id].includes(missingItemId));
  await page.goto(ui + '/assistant?' + new URLSearchParams({ libraryItemId: missingItemId }), { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => (
    document.querySelector('.composer-wrap [aria-label="资料范围"] [role="status"]')?.textContent === '所选资料不可用'
    && document.querySelector('#connection')?.textContent.includes('已连接')
    && document.querySelector('#message')?.disabled === false
  ));
  await page.type('#message', '请核对验收证据');
  assert.equal(await page.$eval('#send', element => element.disabled), true);
  assert.equal(await page.$('.message'), null);
  assert.deepEqual(errors, []);
  console.log('PASS: streamed replies, saved citations, and explicit Data Bank scope with a same-name competitor and removal.');
} catch (error) {
  console.error('NAVIGATION', JSON.stringify(navigation));
  console.error('FRONTEND', frontendLogs);
  if (backend) console.error('BACKEND', backend.logs());
  if (browser) {
    for (const page of await browser.pages()) {
      console.error('PAGE', page.url(), await Promise.race([
        page.evaluate(() => document.body.innerText.slice(0, 2000)).catch(() => ''),
        delay(2000, 'diagnostic timed out'),
      ]));
    }
  }
  throw error;
} finally {
  if (browser) {
    await Promise.race([browser.close().catch(() => {}), delay(5000)]);
    browser.process()?.kill();
  }
  await backend?.cleanup();
  await stopFixtureProcess(frontend);
}
