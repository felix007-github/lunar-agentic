import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import puppeteer from 'puppeteer';
import { stopFixtureProcess } from '../fixtures/lunar-api-fixture.mjs';
import { viteFixtureArgs } from '../fixtures/vite.fixture.mjs';
import { componentAuthResponse, componentFixtureUser } from '../fixtures/auth.fixture.mjs';

const frontendRoot = fileURLToPath(new URL('../../../', import.meta.url));
const contractSource = {
  itemId: '4a401657b7b7',
  title: '软件开发技术服务协议',
  htmlVersion: 'contract-v1',
  section: '第五条 付款节点',
};
const paymentAmount = '二十四万元';
const contractPoints = [
  { text: '验收后支付二十四万元。', citationIds: ['C8'] },
  { text: '项目启动后支付二十四万元。', citationIds: ['C3', 'C2'] },
];
const contractSources = [
  { ...contractSource, id: 'C8', text: paymentAmount, location: { occurrence: 1, matchCount: 2 } },
  { ...contractSource, id: 'C3', text: paymentAmount },
  { ...contractSource, id: 'C2', text: '项目启动款' },
];
const contractItemPath = '/api/library/items/' + contractSource.itemId;
const contractPadding = '<p>付款流程还须核对合同约定、交付记录和相关申请材料。</p>'.repeat(45);
const paymentTable = stage => `<table><tbody><tr><td>${stage}</td><td>${paymentAmount}</td></tr></tbody></table>`;
const contractHtml = `<h2>${contractSource.section}</h2>${contractPadding}${paymentTable('项目启动款')}` +
  `${contractPadding}${paymentTable('项目验收款')}${contractPadding}`;
let canEditContract = false;
let contractVersion = 'contract-v1';
const materialChatId = 'navigation-materials';
const materialRequestId = `${materialChatId}-0`;
const materialTerm = '栖原软件工作室';
const materialSources = [
  { id: 'material:12904eeca712', itemId: '12904eeca712', title: '软件实施交付纠纷案例文书',
    documentType: 'case', match: 'body', text: `被告为${materialTerm}。`, section: '当事人' },
  { id: 'material:314c8f264125', itemId: '314c8f264125', title: `${materialTerm}项目清单`,
    documentType: 'business', match: 'name', text: '资料名称或文件名匹配。' },
];
const materialQuestion = '具体是啥纠纷啊';
const materialOptions = [
  { kind: 'attachment', id: 'dispute-notes', title: '争议梳理.html' },
  { kind: 'library', id: materialSources[0].itemId, title: materialSources[0].title },
];
const disputeAnswer = '根据这份案例文书，争议涉及软件验收和尾款。';
const disputeSources = [
  { ...materialSources[0], id: 'case-evidence-1', section: '争议焦点',
    text: '双方对软件是否达到约定的验收标准以及尾款支付条件是否成就产生争议。' },
  { ...materialSources[0], id: 'case-evidence-2', section: '当事人意见',
    text: '被告主张该软件仍需整改，尾款条件尚未满足。' },
];

function history(id, count) {
  const messages = [];
  for (let index = 0; index < count; index++) {
    const requestId = `${id}-${index}`;
    messages.push({ id: 'user:' + requestId, role: 'user', status: 'complete',
      content: `第 ${index + 1} 轮问题：请核对这段材料中的引用，并说明需要关注的细节。`,
      ...(index === 8 ? { citationDocumentId: 'navigation-html', citationFilename: 'citation-review.html' } : {}),
    });
    messages.push({ id: 'assistant:' + requestId, requestId, role: 'assistant', status: 'complete',
      content: `第 ${index + 1} 轮回复：已经核对这段测试材料。\n\n` +
        Array.from({ length: 4 }, (_, part) => `${part + 1}. 这是用于验证长对话导航的说明，需要保留原文、引用位置以及上下文信息。`).join('\n'),
      ...(id === 'navigation-other' && index === count - 1 ? {
        kind: 'library_contract',
        summary: { conclusion: '根据合同原文整理。', points: contractPoints, limitations: '原文未找到明确的签署日期。' },
        sources: contractSources,
      } : {}),
    });
  }
  return { id, title: id === 'navigation-main' ? '长对话导航测试' : '另一段对话', messages };
}
const chats = new Map([
  ['navigation-main', history('navigation-main', 32)],
  ['navigation-other', history('navigation-other', 3)],
  [materialChatId, { id: materialChatId, title: 'Data Bank 资料检索', messages: [
    { id: 'user:dispute-notes', role: 'user', status: 'complete', content: '上传 HTML',
      citationDocumentId: materialOptions[0].id, citationFilename: materialOptions[0].title },
    { id: 'user:' + materialRequestId, role: 'user', status: 'complete', content: `${materialTerm} 有和他相关的都列出来` },
    { id: 'assistant:' + materialRequestId, requestId: materialRequestId, role: 'assistant', status: 'complete',
      kind: 'library_lookup', content: '找到 2 份匹配资料。', sources: materialSources, summary: {
        conclusion: `Data Bank 中找到 2 份与「${materialTerm}」匹配的资料。`,
        points: materialSources.map(source => ({ text: source.title, citationIds: [source.id] })),
        limitations: '检索覆盖资料名称、文件名及可检索正文。',
      } },
  ] }],
]);
const json = (response, value, status = 200) => {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
  response.end(JSON.stringify(value));
};
let aiStatusProbe = Promise.resolve('ready');
const unavailableReceipts = new Set();
const citationLeaseRequests = [];
const api = createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    if (url.pathname.startsWith(contractItemPath + '/edit-lease')) {
      citationLeaseRequests.push(url.pathname);
    }
    const account = componentAuthResponse(url.pathname, request.method);
    if (account) return json(response, account);
    if (request.method === 'GET' && url.pathname === '/api/risks/reminders/stream') {
      response.writeHead(204);
      return response.end();
    }
    if (url.pathname === '/api/legal/state') return json(response, {
      configured: true, conversations: [...chats.values()].map(({ id, title }) => ({ id, title })),
    });
    if (url.pathname === '/api/legal/ai-status') return json(response, { status: await aiStatusProbe });
    if (request.method === 'GET' && url.pathname.startsWith('/api/legal/conversations/')) {
      const value = chats.get(decodeURIComponent(url.pathname.split('/').at(-1)));
      return json(response, value || { error: '会话不存在' }, value ? 200 : 404);
    }
    if (request.method === 'GET' && url.pathname.startsWith('/api/legal/chat/requests/')) {
      const requestId = decodeURIComponent(url.pathname.split('/').at(-1));
      if (unavailableReceipts.delete(requestId)) return json(response, { error: '暂时无法按请求读取回复。' }, 503);
      const conversation = [...chats.values()].find(chat => chat.messages.some(message => message.requestId === requestId));
      return json(response, conversation || { error: '请求不存在' }, conversation ? 200 : 404);
    }
    if (request.method === 'GET' && url.pathname === contractItemPath) {
      return json(response, {
        item: { id: contractSource.itemId, title: contractSource.title,
          filename: 'contract.html', fileType: 'text/html', htmlVersion: contractVersion, documentType: 'contract',
          intakeSource: 'manual_upload', canEdit: canEditContract,
          canOpenPrivateWorkspace: false },
        content: contractVersion === 'contract-v1' ? contractHtml : paymentTable('尾款'),
      });
    }
    if (request.method === 'POST' && url.pathname === contractItemPath + '/edit-lease') {
      return json(response, { acquired: false, editor: null, version: null });
    }
    if (request.method === 'GET' && url.pathname === contractItemPath + '/edit-lease/events') {
      response.writeHead(204);
      return response.end();
    }
    if (request.method === 'POST' && url.pathname === '/api/legal/chat') {
      let body = '';
      for await (const chunk of request) body += chunk;
      const payload = JSON.parse(body), chat = chats.get(payload.conversationId);
      assert.ok(chat);
      const previousReply = chat.messages.at(-1);
      const answer = { id: 'assistant:' + payload.requestId, requestId: payload.requestId,
        role: 'assistant', content: '', status: 'streaming' };
      chat.messages.push({ id: 'user:' + payload.requestId, role: 'user', content: payload.message, status: 'complete' }, answer);
      response.writeHead(200, { 'Content-Type': 'text/event-stream; charset=utf-8', 'Cache-Control': 'no-cache' });
      const emit = (kind, value) => response.write(`event: ${kind}\ndata: ${JSON.stringify(value)}\n\n`);
      emit('stage', { text: '正在生成测试回复…' });
      if (chat.id === materialChatId) {
        if (payload.message === materialQuestion) {
          Object.assign(answer, { status: 'complete', kind: 'reply', content: '请选择一份资料。',
            materialClarification: { questionMessageId: 'user:' + payload.requestId, options: materialOptions } });
        } else {
          assert.equal(payload.message, '第2份');
          assert.equal(payload.clarificationRequestId, previousReply.requestId);
          assert.equal(payload.attachmentId, undefined);
          Object.assign(answer, { status: 'complete', kind: 'library_document', content: disputeAnswer,
            sources: disputeSources, summary: { conclusion: disputeAnswer, points: [], limitations: '' } });
        }
        unavailableReceipts.add(payload.requestId);
        emit('done', { conversationId: chat.id, requestId: payload.requestId, cached: false });
        return response.end();
      }
      for (let index = 0; index < 42; index++) {
        if (response.destroyed) return;
        const text = '新的补充说明用于验证滚动位置保持不变，正在逐段生成。\n\n';
        answer.content += text;
        emit('delta', { text });
        await delay(65);
      }
      Object.assign(answer, { status: 'complete', kind: 'reply' });
      emit('done', { conversationId: chat.id, requestId: payload.requestId, cached: false });
      return response.end();
    }
    json(response, { error: '测试接口不存在' }, 404);
  } catch (error) {
    if (!response.headersSent) json(response, { error: error.message }, 500);
    else response.end();
  }
});
await new Promise(resolve => api.listen(0, '127.0.0.1', resolve));
const allocator = createServer();
await new Promise(resolve => allocator.listen(0, '127.0.0.1', resolve));
const uiPort = allocator.address().port;
await new Promise(resolve => allocator.close(resolve));
const ui = 'http://127.0.0.1:' + uiPort;
const child = spawn(process.execPath, viteFixtureArgs('message-navigation'), {
  cwd: frontendRoot, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
  env: { ...process.env, LUNAR_API_PORT: String(api.address().port), LUNAR_FRONTEND_PORT: String(uiPort) },
});
let logs = '', browser;
child.stdout.on('data', chunk => logs += chunk);
child.stderr.on('data', chunk => logs += chunk);
child.on('error', error => child.launchError = error);
try {
  let ready = false;
  for (let index = 0; index < 150; index++) {
    if (child.launchError) throw child.launchError;
    if (child.exitCode !== null) throw Error(logs);
    try { if ((await fetch(ui)).ok) { ready = true; break; } } catch { /* Startup polling. */ }
    await delay(100);
  }
  assert.ok(ready, logs);
  browser = await puppeteer.launch({ headless: true });
  const page = await browser.newPage(), errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.setViewport({ width: 1440, height: 1000 });
  const tick = index => `.chat-navigation-tick[data-turn-index="${index}"]`;
  const loaded = () => page.waitForFunction(() => document.querySelector('#message')?.disabled === false);
  const connection = label => page.waitForFunction(text => document.querySelector('#connection')?.textContent === text, {}, label);
  const saved = index => page.waitForFunction(selector => document.querySelector(selector)?.dataset.bookmarked === 'true', {}, tick(index));
  async function visibleTurn(index) {
    const bounds = await page.$eval(tick(index), button => {
      const target = document.getElementById(button.getAttribute('aria-controls')).getBoundingClientRect();
      const header = document.querySelector('.search-heading').getBoundingClientRect();
      const scroll = document.querySelector('#chat-scroll').getBoundingClientRect();
      const navigator = document.querySelector('.chat-message-navigator').getBoundingClientRect();
      return { targetTop: target.top, headerBottom: header.bottom, scrollBottom: scroll.bottom, navigatorTop: navigator.top };
    });
    assert.ok(bounds.targetTop >= bounds.headerBottom, 'A jumped-to message must remain below the floating header');
    assert.ok(bounds.targetTop < bounds.scrollBottom, 'The jumped-to message must be visible in the chat viewport');
    assert.ok(bounds.navigatorTop >= bounds.headerBottom, 'The floating header must not cover navigation ticks');
  }
  aiStatusProbe = Promise.resolve('unconfigured');
  await page.goto(ui + '/assistant?request=navigation-other-1', { waitUntil: 'domcontentloaded' });
  await connection('需要配置助手模型');
  await loaded();
  assert.ok(await page.$('[data-message-request="navigation-other-1"]'), 'A request link opens saved history without a configured model');

  const preferencePrefix = `lunar-user:${componentFixtureUser.id}:`;
  const initialStorage = await page.evaluateOnNewDocument(prefix => {
    localStorage.setItem(prefix + 'loop-legal-bookmarks:navigation-main', '["request:navigation-main-3"]');
  }, preferencePrefix);
  const heldProbe = Promise.withResolvers();
  aiStatusProbe = heldProbe.promise;
  try {
    await page.goto(ui + '/assistant?conversation=navigation-main', { waitUntil: 'domcontentloaded' });
    await loaded();
    await connection('正在探测助手服务…');
    assert.equal(await page.$$eval('.chat-navigation-tick', elements => elements.length), 32);
    assert.equal(await page.$eval('#new-chat', button => button.disabled), false);
    await page.type('#message', '尚未发送的问题');
    assert.equal(await page.$eval('#send', button => button.disabled), true);
  } finally {
    heldProbe.resolve('unavailable');
  }
  await connection('助手服务暂不可用');
  assert.equal(await page.$eval('#send', button => button.disabled), true);
  aiStatusProbe = Promise.resolve('ready');
  await page.locator('#retry-ai-status').click();
  await connection('助手服务已连接');
  assert.equal(await page.$eval('#send', button => button.disabled), false);
  await page.$eval('#message', textarea => { textarea.focus(); textarea.select(); });
  await page.keyboard.press('Backspace');
  await page.removeScriptToEvaluateOnNewDocument(initialStorage.identifier);
  await saved(3);
  assert.deepEqual(await page.evaluate(prefix => [
    localStorage.getItem(prefix + 'assistant-bookmarks:navigation-main'),
    localStorage.getItem(prefix + 'loop-legal-bookmarks:navigation-main'),
  ], preferencePrefix), ['["request:navigation-main-3"]', null], 'a saved bookmark migrates within its account scope');
  assert.equal(await page.$$eval('.chat-navigation-tick', elements => elements.length), 32);
  assert.ok(await page.$eval(tick(0), element => {
    const style = getComputedStyle(element);
    return style.borderTopWidth === '0px' && style.backgroundColor === 'rgba(0, 0, 0, 0)';
  }), 'ticks remain plain marks instead of inheriting the legacy button skin');
  await page.waitForFunction(() => document.querySelector('.chat-navigation-tick[aria-current]')?.dataset.turnIndex === '31');
  const bottom = await page.$eval('#chat-scroll', element => element.scrollTop);
  await page.locator(tick(0)).hover();
  await page.waitForSelector('.chat-navigation-preview-card', { visible: true });
  assert.match(await page.$eval('.chat-navigation-preview-card', element => element.textContent), /第 1 轮问题.*第 1 轮回复/s);
  await page.locator('.chat-navigation-preview-card button[aria-label="收藏此位置"]').click();
  await saved(0);
  assert.equal(await page.$eval('#chat-scroll', element => element.scrollTop), bottom, 'bookmark does not jump');
  const cache = fileURLToPath(new URL('../../../.cache/search/', import.meta.url));
  mkdirSync(cache, { recursive: true });
  await page.screenshot({ path: cache + 'message-navigation-desktop.png', waitForFonts: false });
  await page.reload({ waitUntil: 'domcontentloaded' }); await loaded(); await saved(0);
  await page.locator(tick(0)).click();
  await page.waitForFunction(() => document.querySelector('#chat-scroll').scrollTop < 5);
  await page.focus(tick(0)); await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelector('.chat-navigation-tick[aria-current]')?.dataset.turnIndex === '1');
  await visibleTurn(1);
  await page.keyboard.press('b'); await saved(1);
  await page.keyboard.press('b');
  await page.waitForFunction(selector => !document.querySelector(selector)?.dataset.bookmarked, {}, tick(1));
  await page.locator(tick(8)).hover();
  await page.waitForFunction(() => [...document.querySelectorAll('.chat-navigation-preview-card')].some(element => element.textContent.includes('citation-review.html')));

  await page.locator('[data-conversation="navigation-other"]').click(); await loaded();
  assert.equal(await page.$$eval('.chat-navigation-tick', elements => elements.length), 3);
  assert.equal(await page.$$eval('.chat-navigation-tick[data-bookmarked]', elements => elements.length), 0, 'bookmarks are per conversation');
  const citationLink = index => `.citations a[aria-label="在新标签页查看第 ${index} 条引用的合同原文"]`;
  const contractPath = '/human-loop/' + contractSource.itemId;
  const contractCitationHref = index => `${contractPath}#requestId=navigation-other-2&citation=${contractSources[index - 1].id}`;
  assert.ok(await page.$eval(citationLink(1), (link, text) => {
    const walker = document.createTreeWalker(link.closest('li'), NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode()) && !node.textContent.includes(text)) { /* Locate the prose in this item. */ }
    if (!node) return false;
    const range = document.createRange();
    range.selectNodeContents(node);
    const prose = range.getBoundingClientRect(), citation = link.getBoundingClientRect();
    return link.textContent.trim() === '[1]' &&
      citation.left >= prose.right - 1 && citation.top < prose.bottom && prose.top < citation.bottom;
  }, contractPoints[0].text), 'the first citation follows the prose on the same line');
  for (const index of [1, 2, 3]) {
    assert.deepEqual(await page.$eval(citationLink(index), link => ({
      label: link.textContent.trim(), href: link.getAttribute('href'), target: link.target,
      safe: link.relList.contains('noopener') && link.relList.contains('noreferrer'),
    })), { label: `[${index}]`, href: contractCitationHref(index), target: '_blank', safe: true });
  }
  const chatUrl = page.url();
  for (const [index, stage] of [[1, '项目验收款'], [2, '项目启动款']]) {
    canEditContract = index === 2;
    const sourceHref = contractCitationHref(index);
    const [contractTarget] = await Promise.all([
      browser.waitForTarget(target => target.type() === 'page' && target.url() === ui + sourceHref),
      page.locator(citationLink(index)).click(),
    ]);
    const contractTab = await contractTarget.page();
    assert.ok(contractTab, 'the citation opens the Human Loop tab');
    contractTab.on('pageerror', error => errors.push(error.message));
    const highlightVisible = () => contractTab.waitForFunction((quote, expectedStage) => {
      const editor = document.querySelector('.document-page__editor .ProseMirror');
      if (!editor) return false;
      const marked = [...editor.querySelectorAll('.rich-editor__selection-link-target')];
      if (marked.length !== 1) return false;
      const [highlight] = marked;
      const bounds = highlight.getBoundingClientRect();
      const container = editor.closest('.library-material-review__content, .document-page__editor');
      const viewport = container.getBoundingClientRect();
      const editorViewport = editor.getBoundingClientRect();
      return highlight.textContent.trim() === quote && highlight.closest('tr')?.cells[0].textContent.trim() === expectedStage &&
        (editor.scrollTop > 0 || container.scrollTop > 0) &&
        bounds.top >= Math.max(viewport.top, editorViewport.top) && bounds.bottom <= Math.min(viewport.bottom, editorViewport.bottom);
    }, {}, paymentAmount, stage);
    await highlightVisible();
    assert.equal(contractTab.url(), ui + sourceHref, 'opening the HTML editor retains the citation URL');
    assert.deepEqual(citationLeaseRequests, [], 'opening a citation does not acquire or watch the edit lease');
    if (canEditContract) {
      await contractTab.reload({ waitUntil: 'domcontentloaded' });
      await highlightVisible();
      assert.deepEqual(citationLeaseRequests, [], 'reloading a citation still reads without an edit lease');
      const acquireRequest = contractTab.waitForRequest(request =>
        request.method() === 'POST' && new URL(request.url()).pathname === contractItemPath + '/edit-lease');
      await contractTab.locator('::-p-text(编辑原文)').click();
      assert.equal(JSON.parse((await acquireRequest).postData()).acquire, true, 'the explicit edit action acquires the lease');
      await highlightVisible();
      assert.equal(contractTab.url(), ui + sourceHref);
    } else {
      assert.equal(await contractTab.$('::-p-text(编辑原文)'), null, 'viewers cannot request an edit lease');
    }
    contractVersion = 'contract-v2';
    await contractTab.reload({ waitUntil: 'domcontentloaded' });
    await contractTab.waitForSelector('::-p-text(无法准确定位)');
    await contractTab.waitForSelector('.document-page__editor .ProseMirror');
    assert.equal(await contractTab.$('.rich-editor__selection-link-target'), null,
      'an amount that moved to another row must not carry over a historical highlight');
    contractVersion = 'contract-v1';
    await contractTab.close();
  }
  assert.equal(page.url(), chatUrl, 'opening the contract retains the conversation in the original tab');
  assert.equal(await page.$('.assistant-page--with-preview, .contract-source-preview'), null, 'the citation opens no Assistant preview');
  await page.locator(`[data-conversation="${materialChatId}"]`).click(); await loaded();
  const materialReply = `[data-message-request="${materialRequestId}"]`;
  const materialLinks = await page.$$eval(`${materialReply} a.library-match-link`, links => links.map(link => ({
    title: link.textContent,
    href: link.getAttribute('href'),
    target: link.target,
  })));
  const [bodyMatch, nameMatch] = materialSources;
  assert.deepEqual(materialLinks, [
    { title: bodyMatch.title, href: `/human-loop/${bodyMatch.itemId}#requestId=${materialRequestId}&citation=${encodeURIComponent(bodyMatch.id)}`, target: '_blank' },
    { title: nameMatch.title, href: `/human-loop/${nameMatch.itemId}`, target: '_blank' },
  ]);
  assert.deepEqual(await page.$$eval(`${materialReply} .library-match-meta`, elements => elements.map(element => element.textContent.trim())), [
    '· 判例文书 · 正文匹配', '· 业务文档 · 名称匹配',
  ]);
  await page.locator(`${materialReply} summary`).click();
  assert.ok(await page.$eval(`${materialReply} details[open]`, (details, quote) => details.textContent.includes(quote), bodyMatch.text));
  await page.type('#message', materialQuestion);
  await page.locator('#send').click();
  await loaded();
  const options = '[role="group"][aria-label="选择资料"]';
  await page.waitForSelector(options, { visible: true });
  await page.reload({ waitUntil: 'domcontentloaded' }); await loaded();
  await connection('助手服务已连接');
  await page.waitForSelector(options, { visible: true });
  assert.deepEqual(await page.$$eval(`${options} strong`, titles => titles.map(title => title.textContent)), materialOptions.map(option => option.title));
  assert.deepEqual(await page.$$eval(`${options} .chat-file-hint`, labels => labels.map(label => label.textContent)), ['会话附件', 'Data Bank']);
  await page.locator(`${options} .chat-file-card:nth-child(2)`).click();
  const answerCitations = '.library-answer-citations';
  await page.waitForSelector(answerCitations, { visible: true });
  assert.equal(await page.$(options), null, 'a resolved clarification no longer has active choices');
  const citation = await page.$eval(answerCitations, panel => ({
    requestId: panel.closest('article').dataset.messageRequest,
    answer: panel.closest('.message-content').textContent,
    label: panel.textContent,
    links: [...panel.querySelectorAll('a')].map(link => [link.textContent, link.getAttribute('href')]),
  }));
  assert.ok(citation.answer.includes(disputeAnswer));
  assert.equal(citation.label, '原文出处 [1][2]');
  assert.deepEqual(citation.links, disputeSources.map((source, index) => [
    `[${index + 1}]`, `/human-loop/${source.itemId}#requestId=${citation.requestId}&citation=${source.id}`,
  ]));
  const answerDetails = `[data-message-request="${citation.requestId}"] .turn-info`;
  await page.locator(`${answerDetails} summary`).click();
  assert.deepEqual(await page.$$eval(`${answerDetails}[open] .source p`, quotes => quotes.map(quote => quote.textContent)),
    disputeSources.map(source => source.text));
  await page.click('#new-chat');
  await page.waitForFunction(() => !document.querySelector('.chat-message-navigator'));
  await page.locator('[data-conversation="navigation-main"]').click(); await loaded(); await saved(0);

  await page.type('#message', '测试流式回复时返回前面的对话。');
  await page.click('#send');
  await page.waitForSelector('.assistant.streaming');
  await page.waitForFunction(() => document.querySelectorAll('.chat-navigation-tick').length === 33);
  await page.focus(tick(32)); await page.keyboard.press('b'); await saved(32);
  await page.locator(tick(0)).click();
  await loaded();
  assert.ok(await page.$eval('#chat-scroll', element => element.scrollTop < 5), 'streaming does not pull a historical reader back down');
  await saved(32);
  await page.reload({ waitUntil: 'domcontentloaded' }); await loaded(); await saved(32);
  await page.setViewport({ width: 390, height: 844 });
  await page.locator(tick(0)).click();
  await page.locator(tick(0)).hover();
  await page.waitForSelector('.chat-navigation-preview-card', { visible: true });
  await page.screenshot({ path: cache + 'message-navigation-mobile.png', waitForFonts: false });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.setViewport({ width: 390, height: 500 });
  await page.locator(tick(2)).click();
  await page.waitForFunction(() => document.querySelector('#chat-scroll').scrollTop > 0);
  await visibleTurn(2);
  await page.click('#new-chat-mobile');
  await page.waitForSelector('.welcome');
  await page.waitForFunction(() => document.querySelector('#chat-scroll').scrollTop === 0);
  assert.ok(await page.$eval('.welcome h2', element => element.getBoundingClientRect().top >= document.querySelector('#chat-scroll').getBoundingClientRect().top), 'new chat shows its heading after reading history');
  assert.deepEqual(errors, []);
  console.log('PASS: turn locations, previews, HTML titles, contract citations, material clarification and citations, bookmarks/reload/isolation, click/keyboard navigation, streaming scroll preservation, mobile layout and new-chat scroll reset. In-memory UI fixture only.');
} catch (error) {
  console.error(logs);
  if (browser) for (const page of await browser.pages()) console.error('PAGE', page.url(), await page.evaluate(() => ({
    active: document.activeElement?.outerHTML.slice(0, 250), scroll: document.querySelector('#chat-scroll')?.scrollTop,
    current: document.querySelector('.chat-navigation-tick[aria-current]')?.dataset.turnIndex,
    body: document.body.innerText.slice(-1000),
  })).catch(() => null));
  throw error;
} finally {
  if (browser) { await Promise.race([browser.close().catch(() => {}), delay(5000)]); browser.process()?.kill(); }
  await stopFixtureProcess(child);
  api.closeAllConnections();
  await new Promise(resolve => api.close(resolve));
}
