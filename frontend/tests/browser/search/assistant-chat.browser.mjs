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
const revisedExcerpt = '对软件交付验收结果有异议的，应在十个工作日内书面提出。';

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
  const metricRequests = [];
  const conversationRequests = [];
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
    if (request.method() === 'POST' && path === '/api/legal/chat/metrics') {
      metricRequests.push(JSON.parse(request.postData()));
    }
    if (request.method() === 'POST' && path === '/api/legal/conversations') {
      conversationRequests.push(JSON.parse(request.postData() || '{}'));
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
  const greetingMetrics = page.waitForResponse(response => response.request().method() === 'POST'
    && new URL(response.url()).pathname === '/api/legal/chat/metrics');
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
  assert.equal(metricRequests.length, 0, 'Only the saved reply reports timing');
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

  const metricsResponse = await greetingMetrics;
  assert.equal(metricsResponse.status(), 204);
  assert.equal(metricRequests.length, 1);
  const metrics = metricRequests[0];
  assert.deepEqual(Object.keys(metrics).sort(), ['firstVisibleReplyMs', 'requestId', 'totalMs']);
  assert.equal(metrics.requestId, chatRequests[0].requestId);
  assert.ok(Number.isInteger(metrics.firstVisibleReplyMs) && metrics.firstVisibleReplyMs >= 0);
  assert.equal(metrics.totalMs, Number(timing.answerDisplayMs));
  assert.ok(metrics.firstVisibleReplyMs < metrics.totalMs, 'The streamed reply displays before the saved reply');

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('[data-request-id]');
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  assert.equal(await page.$eval('.assistant .message-content', node => node.textContent), greeting);
  assert.equal(metricRequests.length, 1, 'Reloading a saved reply does not submit its timing again');

  await page.type('#message', '流式错误');
  await page.click('#send');
  await page.waitForFunction(() => document.querySelector('#status')?.textContent.includes('测试连接中断'));
  await page.waitForSelector('.assistant.failed');
  assert.doesNotMatch(await page.$eval('.assistant.failed .message-content', node => node.textContent), /尚未校验/);
  await page.waitForFunction(() => document.querySelector('#message')?.disabled === false);
  assert.equal(metricRequests.length, 1, 'The failed reply does not report timing');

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
  const scopedTitle = item.title || item.filename;
  async function waitForScope(title = scopedTitle) {
    await page.waitForSelector(removeScope, { visible: true });
    await page.waitForFunction(expectedTitle => (
      document.querySelector('.composer-wrap [aria-label="资料范围"] [role="status"]')?.textContent === expectedTitle
      && document.querySelector('#message')?.disabled === false
    ), {}, title);
  }

  async function switchConversation(id) {
    const link = `#conversations [data-conversation="${id}"]`;
    await page.waitForSelector(`${link}[aria-disabled="false"]`, { visible: true });
    await Promise.all([
      page.waitForResponse(response => response.request().method() === 'GET'
        && new URL(response.url()).pathname === '/api/legal/conversations/' + encodeURIComponent(id)),
      page.click(link),
    ]);
    await page.waitForFunction((id, link) => (
      new URL(location.href).searchParams.get('conversation') === id
      && document.querySelector(link)?.getAttribute('aria-current') === 'page'
      && document.querySelector('#message')?.disabled === false
    ), {}, id, link);
  }

  const scopedUrl = ui + '/assistant?' + new URLSearchParams({ libraryItemId: item.id });
  await page.goto(scopedUrl, { waitUntil: 'domcontentloaded' });
  await waitForScope();
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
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
  assert.equal(conversationRequests.at(-1).libraryItemId, item.id);
  const scopedCitation = await page.$eval(scopedCitationSelector, link => link.getAttribute('href'));
  assert.match(scopedCitation, new RegExp(`^/human-loop/${item.id}#.*citation=`));
  const scopedConversation = new URL(page.url()).searchParams.get('conversation');
  assert.ok(scopedConversation);

  const scopedConversationPath = '/api/legal/conversations/' + encodeURIComponent(scopedConversation);
  const scopedHistoryResponse = await backend.fetch(scopedConversationPath);
  assert.equal(scopedHistoryResponse.status, 200);
  const scopedHistory = await scopedHistoryResponse.json();
  const originalSource = scopedHistory.messages.find(message => message.role === 'assistant').sources[0];
  assert.equal(scopedHistory.libraryItemId, item.id);
  assert.equal(originalSource.text, excerpt);
  assert.equal(originalSource.htmlVersion, item.htmlVersion);

  await switchConversation(scopedConversation);
  await waitForScope();
  await switchConversation(history.id);
  await page.waitForSelector(removeScope, { hidden: true });
  await switchConversation(scopedConversation);
  await waitForScope();

  const conversationUrl = ui + '/assistant?' + new URLSearchParams({ conversation: scopedConversation });
  await page.goto(conversationUrl, { waitUntil: 'domcontentloaded' });
  await waitForScope();
  await page.waitForSelector(scopedCitationSelector);
  assert.equal(new URL(page.url()).searchParams.get('libraryItemId'), item.id);

  const revised = await backend.fetch('/api/library/items/' + item.id + '/html', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      html: `<h1>软件实施案例</h1><p>${revisedExcerpt}</p>`,
      expected_version: item.htmlVersion,
    }),
  });
  assert.equal(revised.status, 200, await revised.text());
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  const followupQuestion = '那异议期限呢？';
  await page.type('#message', followupQuestion);
  await page.click('#send');
  await page.waitForFunction(quote => (
    [...document.querySelectorAll('.assistant.complete .message-content')].at(-1)?.textContent.includes(quote)
  ), {}, revisedExcerpt);
  assert.equal(chatRequests.at(-1).message, followupQuestion);
  assert.equal(chatRequests.at(-1).libraryItemId, item.id);
  const followupHistory = await backend.fetch(scopedConversationPath);
  assert.equal(followupHistory.status, 200);
  const latestSources = (await followupHistory.json()).messages.at(-1).sources;
  assert.equal(latestSources.length, 1);
  assert.equal(latestSources[0].itemId, item.id);
  assert.equal(latestSources[0].text, revisedExcerpt);
  assert.notEqual(latestSources[0].revision, originalSource.revision);
  assert.ok(latestSources[0].htmlVersion);
  assert.notEqual(latestSources[0].htmlVersion, originalSource.htmlVersion);

  const [scopeCleared] = await Promise.all([
    page.waitForResponse(response => response.request().method() === 'PATCH'
      && new URL(response.url()).pathname === scopedConversationPath + '/library-scope'),
    page.click(removeScope),
  ]);
  assert.equal(scopeCleared.status(), 200);
  assert.deepEqual(JSON.parse(scopeCleared.request().postData()), { libraryItemId: null });
  assert.equal((await scopeCleared.json()).libraryItemId, null);
  await page.waitForFunction(selector => !document.querySelector(selector), {}, removeScope);
  assert.equal(new URL(page.url()).searchParams.get('libraryItemId'), null);
  assert.equal(new URL(page.url()).searchParams.get('conversation'), scopedConversation);

  await switchConversation(history.id);
  await switchConversation(scopedConversation);
  await page.waitForSelector(removeScope, { hidden: true });
  await page.goto(conversationUrl + '&libraryItemId=' + encodeURIComponent(item.id), { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(selector => (
    document.querySelector('#message')?.disabled === false
    && document.querySelectorAll('.assistant.complete').length === 2
    && !document.querySelector(selector)
  ), {}, removeScope);
  assert.equal(new URL(page.url()).searchParams.get('libraryItemId'), null);
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  await page.type('#message', '你好');
  await page.click('#send');
  await page.waitForFunction(() => {
    const replies = [...document.querySelectorAll('.assistant.complete .message-content')];
    return replies.length === 3 && replies.at(-1).textContent.includes('你好');
  });
  assert.equal(Object.hasOwn(chatRequests.at(-1), 'libraryItemId'), false);

  const pdfQuote = 'The warranty period starts on the date of the signed acceptance form.';
  const printPage = await browser.newPage();
  const pdfForm = new FormData();
  pdfForm.set('document_type', 'report');
  try {
    await printPage.setContent(`<h1>Equipment delivery checklist</h1><p style="break-before:page">${pdfQuote}</p>
      <p style="break-before:page">The warranty period lasts 24 months.</p>`);
    pdfForm.append('files', new Blob([await printPage.pdf()], { type: 'application/pdf' }), 'delivery-checklist.pdf');
  } finally {
    await printPage.close();
  }
  const uploadedPdf = await backend.fetch('/api/library/files', { method: 'POST', body: pdfForm });
  assert.equal(uploadedPdf.status, 201, await uploadedPdf.clone().text());
  const [pdf] = (await uploadedPdf.json()).items;
  const pdfDetail = await backend.fetch(`/api/library/items/${pdf.id}`);
  assert.equal(pdfDetail.status, 200);
  const { item: pdfItem } = await pdfDetail.json();
  assert.ok(pdfItem.pdfVersion);

  const pdfScopeUrl = ui + '/assistant?' + new URLSearchParams({ libraryItemId: pdf.id });
  await page.goto(pdfScopeUrl, { waitUntil: 'domcontentloaded' });
  await waitForScope(pdf.title || pdf.filename);
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  await page.type('#message', 'When does the warranty period begin in the selected PDF?');
  await page.click('#send');
  await page.waitForSelector(scopedCitationSelector);
  const scopedPdfRequest = chatRequests.at(-1);
  assert.equal(scopedPdfRequest.libraryItemId, pdf.id);
  const scopedPdfHistory = await backend.fetch('/api/legal/chat/requests/' + encodeURIComponent(scopedPdfRequest.requestId));
  const scopedPdfSources = (await scopedPdfHistory.json()).messages.at(-1).sources;

  // Only the second page contains the query terms. Start without a title, ID or file scope.
  await page.waitForFunction(() => document.querySelector('#message')?.disabled === false);
  await page.click('#new-chat');
  await page.waitForSelector(removeScope, { hidden: true });
  await page.waitForSelector(scopedCitationSelector, { hidden: true });
  await page.type('#message', 'When does the warranty period begin?');
  await page.click('#send');
  await page.waitForSelector(scopedCitationSelector);
  const pdfRequest = chatRequests.at(-1);
  assert.equal(Object.hasOwn(pdfRequest, 'libraryItemId'), false);
  assert.notEqual(pdfRequest.conversationId, scopedPdfRequest.conversationId);
  const pdfHistory = await backend.fetch('/api/legal/chat/requests/' + encodeURIComponent(pdfRequest.requestId));
  assert.equal(pdfHistory.status, 200);
  const pdfSources = (await pdfHistory.json()).messages.at(-1).sources;
  assert.deepEqual(pdfSources, scopedPdfSources);
  assert.deepEqual(pdfSources.map(source => ({
    itemId: source.itemId, pdfVersion: source.pdfVersion, page: source.page, text: source.text,
  })), [{ itemId: pdf.id, pdfVersion: pdfItem.pdfVersion, page: 2, text: pdfQuote }]);

  const pdfHref = await page.$eval(scopedCitationSelector, link => link.getAttribute('href'));
  const pdfCitationUrl = new URL(pdfHref, ui);
  assert.equal(pdfCitationUrl.pathname, '/human-loop/' + pdf.id);
  assert.deepEqual(Object.fromEntries(new URLSearchParams(pdfCitationUrl.hash.slice(1))), {
    requestId: pdfRequest.requestId,
    citation: pdfSources[0].id,
  });
  const pdfEndpoint = `${ui}/api/library/items/${pdf.id}/download?inline=true`;
  const pdfResponses = [];
  const observePdfLoading = async target => {
    if (target.type() !== 'page') return;
    const tab = await target.page();
    tab?.on('response', response => {
      if (response.url().split('#', 1)[0] === pdfEndpoint) pdfResponses.push(response);
    });
  };
  browser.on('targetcreated', observePdfLoading);
  try {
    const [target] = await Promise.all([
      browser.waitForTarget(candidate => candidate.type() === 'page' && candidate.url() === pdfCitationUrl.href),
      page.locator(scopedCitationSelector).click(),
    ]);
    const pdfPage = await target.page();
    assert.ok(pdfPage, 'A PDF citation opens the existing authenticated document preview');
    const frame = '.library-material-review__pdf-frame';
    try {
      await pdfPage.waitForSelector(frame, { visible: true });
      assert.equal(await pdfPage.$eval('.library-material-review__pdf-evidence blockquote', node => node.textContent), pdfQuote);
      assert.equal(await pdfPage.$eval(frame, iframe => iframe.src), pdfEndpoint + '#page=2');
      for (let attempt = 0; attempt < 100 && !pdfResponses.length; attempt++) await delay(50);
      assert.ok(pdfResponses.some(response => response.ok()
        && /^application\/pdf\b/.test(response.headers()['content-type'] ?? '')
        && /^inline\b/.test(response.headers()['content-disposition'] ?? '')),
      'The browser receives the original PDF inline');
    } finally {
      await pdfPage.close();
    }
  } finally {
    browser.off('targetcreated', observePdfLoading);
  }

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector(scopedCitationSelector);
  await page.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('已连接'));
  await page.type('#message', '那有效期多久？');
  await page.click('#send');
  await page.waitForFunction(() => [...document.querySelectorAll('.assistant.complete .message-content')]
    .at(-1)?.textContent.includes('24 months'));
  const pdfFollowup = chatRequests.at(-1);
  assert.equal(pdfFollowup.libraryItemId, undefined);
  assert.equal(pdfFollowup.conversationId, pdfRequest.conversationId);
  const verified = await backend.fetch('/api/legal/chat/requests/' + encodeURIComponent(pdfFollowup.requestId));
  const [duration] = (await verified.json()).messages.at(-1).sources;
  assert.deepEqual([duration.itemId, duration.page, duration.pdfVersion], [pdf.id, 3, pdfItem.pdfVersion]);

  const cache = new URL('../../../.cache/search/', import.meta.url);
  mkdirSync(cache, { recursive: true });
  await page.screenshot({
    path: fileURLToPath(new URL('search-desktop.png', cache)), fullPage: true, waitForFonts: false,
  });
  assert.equal(await page.$('a[href^="/flows"]'), null);

  const sharedChatResponse = await backend.fetch('/api/legal/conversations', { method: 'POST' });
  assert.equal(sharedChatResponse.status, 200);
  const sharedChat = await sharedChatResponse.json();
  const sharedChatUrl = ui + '/assistant?' + new URLSearchParams({ conversation: sharedChat.id });
  const otherTab = await browser.newPage();
  otherTab.setDefaultTimeout(30000);
  otherTab.setDefaultNavigationTimeout(120000);
  otherTab.on('pageerror', error => errors.push(error.message));
  // Drop incoming chat notifications in the first tab while it can still notify its peer.
  const missedNotice = await page.evaluateOnNewDocument(channelName => {
    const NativeBroadcastChannel = window.BroadcastChannel;
    window.BroadcastChannel = class extends NativeBroadcastChannel {
      constructor(name) {
        super(name);
        if (name === channelName) {
          this.addEventListener('message', event => event.stopImmediatePropagation());
        }
      }
    };
  }, `lunar-assistant-history:${backend.user.id}`);
  try {
    async function openSharedChat(tab) {
      await tab.bringToFront();
      await tab.goto(sharedChatUrl, { waitUntil: 'domcontentloaded' });
      await tab.waitForFunction(id => (
        document.querySelector(`[data-conversation="${id}"]`)?.getAttribute('aria-current') === 'page'
        && document.querySelector('#connection')?.textContent.includes('已连接')
        && document.querySelector('#message')?.disabled === false
      ), { polling: 100 }, sharedChat.id);
      assert.equal(await tab.$('.message'), null, 'Both tabs start from the empty saved history');
    }

    async function sendInTab(tab, question) {
      await tab.bringToFront();
      await tab.type('#message', question);
      const [response] = await Promise.all([
        tab.waitForResponse(response => response.request().method() === 'POST'
          && new URL(response.url()).pathname === '/api/legal/chat'),
        tab.click('#send'),
      ]);
      assert.equal(response.status(), 200);
      assert.match(response.headers()['content-type'], /^text\/event-stream/);
      const { conversationId, requestId } = JSON.parse(response.request().postData());
      assert.equal(conversationId, sharedChat.id);
      await tab.waitForSelector(`.assistant.complete[data-message-request="${requestId}"]`);
      await tab.waitForFunction(() => document.querySelector('#message')?.disabled === false);
      return requestId;
    }

    await openSharedChat(page);
    await openSharedChat(otherTab);
    const peerQuestion = '另一标签页保存的消息';
    const currentQuestion = '当前标签页随后提交的问题';
    const peerRequest = await sendInTab(otherTab, peerQuestion);
    assert.equal(await page.$('.message'), null, 'The first tab missed the other tab’s notification');
    const currentRequest = await sendInTab(page, currentQuestion);
    assert.ok(completionReads.includes('/api/legal/chat/requests/' + encodeURIComponent(currentRequest)),
      'A stale local snapshot must read the saved conversation');

    assert.deepEqual(
      await page.$$eval('.message.user .message-content', messages => messages.map(message => message.textContent.trim())),
      [peerQuestion, currentQuestion],
      'Finishing a turn in the first tab also displays the other tab’s saved question',
    );
    assert.deepEqual(
      await page.$$eval('.assistant.complete', messages => messages.map(message => message.dataset.messageRequest)),
      [peerRequest, currentRequest],
      'The stale tab catches up to both saved replies without reloading the page',
    );
    await otherTab.waitForFunction(id => (
      document.querySelector(`.assistant.complete[data-message-request="${id}"]`) !== null
    ), { polling: 100 }, currentRequest);
    assert.deepEqual(
      await otherTab.$$eval('.assistant.complete', messages => messages.map(message => message.dataset.messageRequest)),
      [peerRequest, currentRequest],
      'The idle tab also catches up when another tab finishes the turn',
    );
  } finally {
    await page.removeScriptToEvaluateOnNewDocument(missedNotice.identifier);
    await otherTab.close();
  }

  await page.goto(scopedUrl, { waitUntil: 'domcontentloaded' });
  await waitForScope();
  await page.$eval('.citation-file-input', (input, quote) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File(['<p>' + quote + '</p>'], 'attachment-B.html', { type: 'text/html' }));
    input.files = transfer.files;
    input.dispatchEvent(new Event('change', { bubbles: true }));
  }, excerpt);
  await page.waitForSelector('.assistant-page--with-preview');
  await page.waitForSelector(removeScope, { hidden: true });
  await page.waitForFunction(() => !document.querySelector('#message')?.disabled);
  assert.equal(new URL(page.url()).searchParams.get('libraryItemId'), null);
  await page.type('#message', '具体是啥纠纷啊');
  await page.click('#send');
  await page.waitForFunction(quote => [...document.querySelectorAll('.assistant.complete .message-content')]
    .at(-1)?.textContent.includes(quote), {}, excerpt);
  const switched = chatRequests.at(-1);
  assert.ok(switched.attachmentId);
  assert.equal(switched.libraryItemId, undefined);
  const switchedHistory = await (await backend.fetch('/api/legal/conversations/' + switched.conversationId)).json();
  assert.equal(switchedHistory.libraryItemId, null);
  assert.equal(switchedHistory.messages.at(-1).attachmentContext.id, switched.attachmentId);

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
  console.log('PASS: streamed replies, cross-tab history, saved citations, Data Bank scope, same-document follow-up, full-library PDF search and citation page navigation.');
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
