import { startLunarApiFixture, stopFixtureProcess } from '../fixtures/lunar-api-fixture.mjs';
import puppeteer from 'puppeteer';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { randomUUID } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { startTools } from '../fixtures/tools.fixture.mjs';
import { viteFixtureArgs } from '../fixtures/vite.fixture.mjs';

const app = fileURLToPath(new URL('../../../', import.meta.url));
const service = fileURLToPath(new URL('../../../../services/lunar-api/', import.meta.url));
async function port() {
  const server = createServer();
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const value = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return value;
}
const [apiPort, uiPort, toolsPort] = await Promise.all([port(), port(), port()]);
const api = `http://127.0.0.1:${apiPort}`, ui = `http://127.0.0.1:${uiPort}`;
const env = { ...process.env, LUNAR_API_PORT: String(apiPort), LUNAR_FRONTEND_PORT: String(uiPort) };
const children = [];
let browser, backend;
function launch(command, args, cwd) {
  const child = spawn(command, args, { cwd, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  children.push(child);
  let logs = '';
  child.stdout.on('data', data => logs += data);
  child.stderr.on('data', data => logs += data);
  child.on('error', error => child.launchError = error);
  child.logs = () => logs;
  return child;
}
async function ready(url, child) {
  for (let i = 0; i < 150; i++) {
    if (child.launchError) throw child.launchError;
    if (child.exitCode !== null) throw Error(child.logs());
    try { if ((await fetch(url)).ok) return; } catch { /* Startup polling. */ }
    await delay(100);
  }
  throw Error(child.logs());
}
try {
  await startTools(launch, toolsPort);
  backend = await startLunarApiFixture({ mode: 'stream', origin: ui, port: apiPort,
    dataDir: service + '.cache/browser/' + randomUUID(), toolsUrl: `http://127.0.0.1:${toolsPort}/mcp` });
  const frontend = launch(process.execPath, viteFixtureArgs('conversation-actions'), app);
  await ready(ui, frontend);
  async function create() {
    const response = await backend.fetch(api + '/api/legal/conversations', { method: 'POST', headers: { Origin: ui } });
    assert.equal(response.status, 200);
    return (await response.json()).id;
  }
  const first = await create(), second = await create(), third = await create();
  browser = await puppeteer.launch({ headless: true, protocolTimeout: 30000 });
  const page = await browser.newPage(), errors = [];
  await backend.authenticatePage(page);
  page.on('pageerror', error => errors.push(error.message));
  await page.setViewport({ width: 1440, height: 1000 });
  const row = id => `[data-conversation="${id}"]`;
  const popup = id => '#conversation-context-menu-' + id;
  async function animationsFinished() {
    await page.waitForFunction(() => {
      const panels = document.querySelectorAll('.search-conversation-dropdown, .search-conversation-modal, .ant-modal-mask');
      return [...panels].every(element => !/\bant-(?:slide-up|zoom|fade)-(?:appear|enter|leave)/.test(element.className));
    });
  }
  async function dialogOpen() {
    await page.waitForSelector('.search-conversation-modal[role="dialog"]', { visible: true });
    await animationsFinished();
    await page.waitForFunction(() => document.activeElement?.closest('.search-conversation-modal'));
  }
  const dialogClosed = () => page.waitForFunction(() => !document.querySelector('.search-conversation-modal[role="dialog"]'));
  async function loaded() { await page.waitForFunction(() => document.querySelector('#message')?.disabled === false); }
  async function menu(id, action) {
    await page.locator(row(id)).click({ button: 'right' });
    await page.waitForFunction(selector => document.querySelector(selector)?.getAttribute('aria-expanded') === 'true', {}, row(id));
    await page.waitForSelector(popup(id), { visible: true });
    await animationsFinished();
    await page.locator(`${popup(id)} li:nth-child(${action === 'rename' ? 1 : 2})`).click();
    await dialogOpen();
  }
  async function title(value) {
    const input = await page.waitForSelector('#conversation-name', { visible: true });
    await input.focus();
    await page.keyboard.down('Control'); await page.keyboard.press('KeyA'); await page.keyboard.up('Control');
    await page.keyboard.press('Backspace');
    if (value) await page.keyboard.type(value);
  }
  const preferencePrefix = `lunar-user:${backend.user.id}:`;
  const initialStorage = await page.evaluateOnNewDocument((id, prefix) => {
    localStorage.setItem(prefix + 'loop-legal-conversation', id);
  }, first, preferencePrefix);
  await page.goto(ui + '/search', { waitUntil: 'domcontentloaded' });
  await loaded();
  await page.removeScriptToEvaluateOnNewDocument(initialStorage.identifier);
  assert.equal(new URL(page.url()).searchParams.get('conversation'), first);
  assert.deepEqual(await page.evaluate(prefix => [
    localStorage.getItem(prefix + 'assistant-conversation'),
    localStorage.getItem(prefix + 'loop-legal-conversation'),
  ], preferencePrefix), [first, null], 'the remembered conversation migrates within its account scope');
  await page.$eval(row(second), element => element.dispatchEvent(new MouseEvent('contextmenu', {
    bubbles: true, cancelable: true, clientX: innerWidth - 1, clientY: innerHeight - 1,
  })));
  await page.waitForSelector(popup(second), { visible: true });
  await animationsFinished();
  assert.equal(new URL(page.url()).searchParams.get('conversation'), first, 'right-click does not select the chat');
  await page.waitForFunction(() => {
    const element = document.querySelector('.search-conversation-dropdown:not(.ant-dropdown-hidden) [role="menu"]');
    if (!element) return false;
    const r = element.getBoundingClientRect();
    return r.left >= 0 && r.top >= 0 && r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1;
  });
  await page.waitForFunction(() => document.activeElement?.closest('[role="menu"]'));
  await page.focus(`${popup(second)} li:first-child`);
  await page.keyboard.press('ArrowDown');
  await page.waitForFunction(() => document.activeElement?.textContent.trim() === '删除');
  await page.keyboard.press('Escape');
  await page.waitForFunction(selector => !document.querySelector(selector), {}, popup(second));
  await page.waitForFunction(id => document.activeElement?.dataset.conversation === id, {}, second);
  await page.keyboard.down('Shift'); await page.keyboard.press('F10'); await page.keyboard.up('Shift');
  await page.waitForSelector(popup(second), { visible: true });
  await animationsFinished();
  const cache = fileURLToPath(new URL('../../../.cache/search/', import.meta.url));
  mkdirSync(cache, { recursive: true });
  await page.screenshot({ path: cache + 'conversation-menu.png', waitForFonts: false });
  await page.mouse.click(900, 350);
  await page.waitForFunction(selector => !document.querySelector(selector), {}, popup(second));
  await animationsFinished();
  console.log('PASS: menu placement, keyboard, Escape and outside dismissal.');

  await menu(second, 'rename');
  await title(' ');
  await page.waitForFunction(() => document.querySelector('#conversation-dialog-submit')?.disabled);
  await title('合同引用核对');
  await page.screenshot({ path: cache + 'conversation-rename.png', waitForFonts: false });
  await page.click('#conversation-dialog-submit'); await dialogClosed(); await loaded();
  assert.equal(await page.$eval(row(second), element => element.textContent), '合同引用核对');
  console.log('PASS: rename and persisted reload.');
  assert.equal(new URL(page.url()).searchParams.get('conversation'), first);
  await page.reload({ waitUntil: 'domcontentloaded' }); await loaded();
  assert.equal(await page.$eval(row(second), element => element.textContent), '合同引用核对');

  // A failed mutation must leave the saved name and the retry/cancel dialog intact.
  const failPatch = request => request.method() === 'PATCH'
    ? request.respond({ status: 503, contentType: 'application/json', body: JSON.stringify({ error: '保存失败（测试）' }) })
    : request.continue();
  await page.setRequestInterception(true); page.on('request', failPatch);
  await menu(second, 'rename'); await title('不应保存');
  await page.click('#conversation-dialog-submit');
  await page.waitForFunction(() => document.querySelector('[role="alert"]')?.textContent.includes('保存失败（测试）'));
  assert.equal(await page.$eval(row(second), element => element.textContent), '合同引用核对');
  await page.screenshot({ path: cache + 'conversation-rename-error.png', waitForFonts: false });
  await page.click('#conversation-dialog-cancel'); await dialogClosed();
  page.off('request', failPatch); await page.setRequestInterception(false);
  console.log('PASS: failed rename preserves saved title and dialog.');

  await menu(third, 'delete');
  await page.screenshot({ path: cache + 'conversation-delete.png', waitForFonts: false });
  await page.keyboard.press('Escape'); await dialogClosed();
  assert.ok(await page.$(row(third)), 'cancelling deletion preserves chat');
  await menu(third, 'delete'); await page.click('#conversation-dialog-submit'); await dialogClosed(); await loaded();
  assert.equal(await page.$(row(third)), null);
  assert.equal(new URL(page.url()).searchParams.get('conversation'), first);
  await page.reload({ waitUntil: 'domcontentloaded' }); await loaded();
  assert.equal(await page.$(row(third)), null, 'deleted chat stays deleted after reload');
  console.log('PASS: cancel deletion and delete a noncurrent chat.');

  await page.click(row(second)); await loaded();
  await menu(second, 'delete'); await page.click('#conversation-dialog-submit'); await dialogClosed(); await loaded();
  assert.equal(new URL(page.url()).searchParams.get('conversation'), null);
  assert.equal(await page.evaluate(prefix => localStorage.getItem(prefix + 'assistant-conversation'), preferencePrefix), null);
  assert.ok(await page.$('.welcome'));
  assert.ok(await page.$(row(first)));
  await menu(first, 'delete'); await page.click('#conversation-dialog-submit'); await dialogClosed(); await loaded();
  await page.reload({ waitUntil: 'domcontentloaded' }); await loaded();
  assert.equal(await page.$$eval('[data-conversation]', items => items.length), 0);
  assert.ok(await page.$('.welcome'));
  assert.equal(await page.evaluate(() => document.body.style.overflow), '', 'closing modal releases body lock');
  assert.deepEqual(errors, []);
  console.log('PASS: context menu, viewport clamping, keyboard and outside dismissal, rename persistence/validation/failure, cancel/delete other/current/last chats. Isolated fixture data only.');
} catch (error) {
  for (const child of children) console.error(child.logs());
  if (browser) for (const page of await browser.pages()) {
    console.error('PAGE_STATE', await page.evaluate(() => ({
      url: location.href, active: document.activeElement?.outerHTML.slice(0, 300),
      dialog: document.querySelector('.search-conversation-modal')?.outerHTML.slice(0, 300),
      menus: [...document.querySelectorAll('.search-conversation-dropdown')].map(element => ({
        className: element.className, text: element.textContent, rect: element.getBoundingClientRect().toJSON(),
      })),
    })).catch(() => null));
  }
  throw error;
} finally {
  if (browser) { await Promise.race([browser.close().catch(() => {}), delay(5000)]); browser.process()?.kill(); }
  await backend?.cleanup();
  await Promise.all(children.map(stopFixtureProcess));
}
