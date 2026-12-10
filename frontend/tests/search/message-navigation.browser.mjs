import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import puppeteer from 'puppeteer';
import { stopFixtureProcess } from '../../scripts/lunar-api-fixture.mjs';
import { viteFixtureArgs } from './vite.fixture.mjs';
import { componentAuthResponse, componentFixtureUser } from './auth.fixture.mjs';

const frontendRoot = fileURLToPath(new URL('../../', import.meta.url));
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
    });
  }
  return { id, title: id === 'navigation-main' ? '长对话导航测试' : '另一段对话', messages };
}
const chats = new Map([['navigation-main', history('navigation-main', 32)], ['navigation-other', history('navigation-other', 3)]]);
const json = (response, value, status = 200) => {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' });
  response.end(JSON.stringify(value));
};
const api = createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost');
    const account = componentAuthResponse(url.pathname);
    if (account) return json(response, account);
    if (url.pathname === '/api/legal/state') return json(response, {
      configured: true, tasks: [], conversations: [...chats.values()].map(({ id, title }) => ({ id, title })),
    });
    if (request.method === 'GET' && url.pathname.startsWith('/api/legal/conversations/')) {
      const value = chats.get(decodeURIComponent(url.pathname.split('/').at(-1)));
      return json(response, value || { error: '会话不存在' }, value ? 200 : 404);
    }
    if (request.method === 'POST' && url.pathname === '/api/legal/chat') {
      let body = '';
      for await (const chunk of request) body += chunk;
      const payload = JSON.parse(body), chat = chats.get(payload.conversationId);
      assert.ok(chat);
      const answer = { id: 'assistant:' + payload.requestId, requestId: payload.requestId,
        role: 'assistant', content: '', status: 'streaming' };
      chat.messages.push({ id: 'user:' + payload.requestId, role: 'user', content: payload.message, status: 'complete' }, answer);
      response.writeHead(200, { 'Content-Type': 'text/event-stream; charset=utf-8', 'Cache-Control': 'no-cache' });
      const emit = (kind, value) => response.write(`event: ${kind}\ndata: ${JSON.stringify(value)}\n\n`);
      emit('stage', { text: '正在生成测试回复…' });
      for (let index = 0; index < 42; index++) {
        if (response.destroyed) return;
        const text = '新的补充说明用于验证滚动位置保持不变，正在逐段生成。\n\n';
        answer.content += text;
        emit('delta', { text });
        await delay(65);
      }
      answer.status = 'complete';
      emit('done', { conversation: chat, result: { kind: 'reply' } });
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
  const preferencePrefix = `lunar-user:${componentFixtureUser.id}:`;
  const initialStorage = await page.evaluateOnNewDocument(prefix => {
    localStorage.setItem(prefix + 'loop-legal-bookmarks:navigation-main', '["request:navigation-main-3"]');
  }, preferencePrefix);
  await page.goto(ui + '/search?conversation=navigation-main', { waitUntil: 'domcontentloaded' });
  await loaded();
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
  const cache = fileURLToPath(new URL('../../.cache/search/', import.meta.url));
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
  assert.ok(await page.$eval('#chat-scroll', element => element.scrollHeight > element.clientHeight), 'compact empty state exercises overflow');
  assert.ok(await page.$eval('.welcome h2', element => element.getBoundingClientRect().top >= document.querySelector('#chat-scroll').getBoundingClientRect().top), 'new chat shows its heading after reading history');
  assert.deepEqual(errors, []);
  console.log('PASS: turn locations, previews, HTML titles, bookmarks/reload/isolation, click/keyboard navigation, streaming scroll preservation, mobile layout and new-chat scroll reset. In-memory UI fixture only.');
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
