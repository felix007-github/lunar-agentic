import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import puppeteer from 'puppeteer';

// Navigation is read-only. Every business request stays in this local fixture.
const directory = fileURLToPath(new URL(`../.cache/app-navigation/${randomUUID()}/`, import.meta.url));
mkdirSync(directory, { recursive: true });
const vite = await createServer({
  root: fileURLToPath(new URL('..', import.meta.url)),
  cacheDir: fileURLToPath(new URL('../node_modules/.vite-e2e/app-navigation', import.meta.url)),
  server: { host: '127.0.0.1', port: 0 },
  define: Object.fromEntries(Object.entries({
    VITE_API_URL: '/api', VITE_CORE_API_URL: '/api',
    VITE_AI_EDITOR_ENDPOINT: '/api/ai-editor/chat',
    VITE_AI_RETRIEVAL_ENDPOINT: '/api/ai-editor/retrieval',
    VITE_LEGAL_API_URL: '/api/legal', VITE_RSI_API_URL: '/api/rsi',
  }).map(([key, value]) => [`import.meta.env.${key}`, JSON.stringify(value)])),
});
const errors = [], writes = [], unexpected = [], requests = [], requestFailures = [];
const routes = [
  ['/files-center', '.files-center-container'], ['/search', '.search-page'],
  ['/flows', '.flows-page'], ['/evaluations', '.evaluations-page'],
];
const catalog = {
  schemaVersion: 'agent-evaluation/v1', datasets: [],
  evaluator: { version: 'navigation-fixture', fingerprint: 'a'.repeat(64) },
  executor: { online: false, error: '只读导航测试，未配置模型。' },
  limits: { maxCalls: 160, maxRepetitions: 3, maxPromptChars: 1600 },
  defaults: { datasetId: '', baseline: { modelId: '', prompt: '', strategyId: 'direct' }, candidate: { modelId: '', prompt: '', strategyId: 'direct' }, repetitions: 1 },
};
const reviewCase = { review_case_id: 'navigation-case', pdf_file_id: 'navigation-pdf', html_file_id: 'navigation-html', pdf_filename: 'navigation.pdf', html_filename: 'Navigation document', created_at: '2026-11-21T00:00:00Z', update_at: '2026-11-21T00:00:00Z' };
let browser, page;
try {
  await vite.listen();
  const origin = new URL(vite.resolvedUrls.local[0]).origin;
  browser = await puppeteer.launch({ headless: 'shell', timeout: 120_000 });
  page = await browser.newPage();
  page.setDefaultTimeout(30_000);
  page.setDefaultNavigationTimeout(120_000);
  await page.setViewport({ width: 1600, height: 1000 });
  page.on('pageerror', error => errors.push(error.message));
  page.on('requestfailed', request => {
    requestFailures.push({ url: request.url(), error: request.failure()?.errorText });
    if (request.failure()?.errorText !== 'net::ERR_ABORTED') errors.push(`${request.url()}: ${request.failure()?.errorText}`);
  });
  await page.setRequestInterception(true);
  async function intercept(request) {
    const url = new URL(request.url());
    const json = (body, status = 200) => request.respond({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (url.pathname.startsWith('/api/')) {
      requests.push(`${request.method()} ${url.pathname}`);
      if (request.method() !== 'GET') { writes.push(`${request.method()} ${url.pathname}`); return json({ error: 'Navigation must not write or call models.' }, 500); }
      const body = new Map([
        ['/api/review-cases', { items: [], total: 0 }],
        ['/api/review-cases/navigation-case', reviewCase],
        ['/api/ai-editor/documents/navigation-case/messages', { items: [], has_more: false }],
        ['/api/ai-editor/runs', { items: [] }],
        ['/api/legal/state', { configured: false, conversations: [], tasks: [] }],
        ['/api/rsi/legal', { business: { online: true, conversations: [] }, runs: [], running: false }],
        ['/api/rsi/review', { cases: [] }],
        ['/api/rsi/evaluations/catalog', catalog],
        ['/api/rsi/evaluations/runs', { items: [] }],
      ]).get(url.pathname);
      if (url.pathname === '/api/files/navigation-html/download') return request.respond({ status: 200, contentType: 'text/html; charset=utf-8', body: '<!doctype html><html><body><p id="navigation-paragraph">Navigation preserves this editor.</p></body></html>' });
      if (body !== undefined) return json(body);
      unexpected.push(requests.at(-1)); return json({ error: 'Unexpected navigation fixture request.' }, 500);
    }
    if (url.origin !== origin && ['fetch', 'xhr'].includes(request.resourceType())) {
      unexpected.push(`${request.method()} ${url.origin}${url.pathname}`);
      return request.abort();
    }
    return request.continue();
  }
  page.on('request', request => { void intercept(request).catch(error => errors.push(`Request interception: ${error.message}`)); });

  async function noOverflow() {
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, 'The application must fit the viewport horizontally');
  }
  async function active(href) {
    assert.equal(await page.$eval('.app-navigation a.active[aria-current="page"]', element => element.getAttribute('href')), href);
    assert.equal((await page.$$('.app-navigation a[aria-current="page"]')).length, 1);
  }
  async function sameDocument() {
    assert.equal(await page.evaluate(() => window.__platformNavigationMarker), 'same-react-document');
    assert.equal((await page.$$('#lunar-agent-app')).length, 1);
    assert.equal((await page.$$('nav.app-navigation[aria-label="工作台导航"]')).length, 1);
  }
  async function sidebarWidth(width) {
    await page.waitForFunction(expected => Math.abs(document.querySelector('.app-sidebar').getBoundingClientRect().width - expected) < 2, {}, width);
  }
  async function navigate(href, selector, mobile = false) {
    if (mobile) await page.click('[aria-label="打开导航"]');
    await page.click(`.app-navigation a[href="${href}"]`);
    await page.waitForSelector(selector, { visible: true });
    assert.equal(new URL(page.url()).pathname, href);
    await active(href); await sameDocument(); await noOverflow();
    if (mobile) {
      await page.waitForSelector('[aria-label="打开导航"][aria-expanded="false"]');
      await page.waitForSelector('#platform-navigation', { hidden: true });
    }
  }

  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.files-center-container');
  await page.evaluate(() => { window.__platformNavigationMarker = 'same-react-document'; window.__navigationContent = document.querySelector('.files-center-container'); });
  await sidebarWidth(200);
  assert.deepEqual(await page.$$eval('.app-navigation a', elements => elements.map(element => element.getAttribute('href'))), routes.map(([href]) => href));
  const desktop = await page.evaluate(() => {
    const sidebar = document.querySelector('.app-sidebar').getBoundingClientRect();
    const content = document.querySelector('.app-content').getBoundingClientRect();
    const links = [...document.querySelectorAll('.app-navigation a')].map(element => element.getBoundingClientRect());
    return { left: sidebar.left, top: sidebar.top, height: sidebar.height, viewportHeight: innerHeight, contentLeft: content.left, sidebarRight: sidebar.right, vertical: links.every((link, index) => index === 0 || link.top >= links[index - 1].bottom) };
  });
  assert.equal(desktop.left, 0); assert.equal(desktop.top, 0);
  assert.ok(Math.abs(desktop.height - desktop.viewportHeight) < 2);
  assert.ok(desktop.contentLeft >= desktop.sidebarRight - 1); assert.equal(desktop.vertical, true);
  await active('/files-center'); await noOverflow();
  await page.screenshot({ path: directory + 'navigation-desktop.png', fullPage: true, waitForFonts: false });
  const collapse = '[aria-label="收起导航"]', expand = '[aria-label="展开导航"]';
  assert.equal(await page.$eval(collapse, element => element.getAttribute('aria-controls')), 'platform-navigation');
  assert.equal(await page.$eval(collapse, element => element.getAttribute('aria-expanded')), 'true');
  await page.click(collapse); await sidebarWidth(72);
  assert.equal(await page.$eval(expand, element => element.getAttribute('aria-expanded')), 'false');
  assert.equal(await page.evaluate(() => window.__navigationContent === document.querySelector('.files-center-container')), true, 'Collapsing must retain the mounted business page');
  await page.click(expand); await sidebarWidth(200);
  assert.equal(await page.evaluate(() => window.__navigationContent === document.querySelector('.files-center-container')), true);
  for (const [href, selector] of routes.slice(1)) await navigate(href, selector);
  await navigate('/search', '.search-page');
  await page.waitForSelector('.search-page textarea:not(:disabled)');
  await page.type('.search-page textarea', '保留尚未发送的问题');
  await page.click(collapse); await sidebarWidth(72); await page.click(expand); await sidebarWidth(200);
  assert.equal(await page.$eval('.search-page textarea', element => element.value), '保留尚未发送的问题');

  await page.setViewport({ width: 901, height: 844 });
  await page.waitForSelector(collapse, { visible: true }); await sidebarWidth(200);
  await page.setViewport({ width: 900, height: 844 });
  await page.waitForSelector('[aria-label="打开导航"]', { visible: true });
  await sameDocument();
  await page.setViewport({ width: 390, height: 844 });
  const open = '[aria-label="打开导航"]', close = '[aria-label="关闭导航"]';
  await page.waitForSelector(open, { visible: true });
  await page.waitForSelector('#platform-navigation', { hidden: true });
  await noOverflow();
  assert.equal(await page.$eval(open, element => element.getAttribute('aria-controls')), 'platform-navigation');
  const closedTop = await page.$eval('.app-content', element => element.getBoundingClientRect().top);
  await page.click('#history-toggle');
  await page.waitForSelector('.search-page .sidebar.open', { visible: true });
  async function drawerBelowNavigation() {
    const geometry = await page.evaluate(() => {
      const sidebar = document.querySelector('.app-sidebar').getBoundingClientRect();
      const drawer = document.querySelector('.search-page .sidebar.open').getBoundingClientRect();
      const toggle = document.querySelector('.app-mobile-navigation-toggle');
      const button = toggle.getBoundingClientRect();
      return { navigationBottom: sidebar.bottom, drawerTop: drawer.top, drawerBottom: drawer.bottom, viewportHeight: innerHeight, toggleReachable: document.elementFromPoint(button.left + button.width / 2, button.top + button.height / 2)?.closest('button') === toggle };
    });
    assert.ok(geometry.drawerTop >= geometry.navigationBottom - 1, 'The search conversation drawer must stay below global navigation');
    assert.ok(geometry.drawerBottom <= geometry.viewportHeight + 1);
    assert.equal(geometry.toggleReachable, true, 'The conversation drawer must not cover the global menu button');
  }
  await drawerBelowNavigation();
  await page.click(open);
  await page.waitForSelector('#platform-navigation', { visible: true });
  assert.equal(await page.$eval(close, element => element.getAttribute('aria-expanded')), 'true');
  const panel = await page.evaluate(() => {
    const nav = document.querySelector('#platform-navigation'), box = nav.getBoundingClientRect();
    const links = [...nav.querySelectorAll('a')].map(element => element.getBoundingClientRect());
    return { contentTop: document.querySelector('.app-content').getBoundingClientRect().top, navBottom: box.bottom, modal: Boolean(nav.closest('[role="dialog"]')), vertical: links.every((link, index) => index === 0 || link.top >= links[index - 1].bottom) };
  });
  assert.ok(panel.contentTop > closedTop); assert.ok(panel.contentTop >= panel.navBottom - 1);
  assert.equal(panel.modal, false); assert.equal(panel.vertical, true); await noOverflow();
  await drawerBelowNavigation();
  assert.equal(await page.$eval('.search-page textarea', element => element.value), '保留尚未发送的问题', 'Opening the mobile panel must retain the page state');
  await page.screenshot({ path: directory + 'navigation-mobile-open.png', fullPage: true, waitForFonts: false });
  await page.focus('.app-navigation a[href="/flows"]'); await page.keyboard.press('Escape');
  await page.waitForSelector(open, { visible: true }); await page.waitForSelector('#platform-navigation', { hidden: true });
  assert.equal(await page.$eval(open, element => element === document.activeElement), true, 'Escape returns focus to the navigation toggle');
  await page.click(open); await page.click(close); await page.waitForSelector('#platform-navigation', { hidden: true });
  for (const [href, selector] of [routes[2], routes[3], routes[0]]) await navigate(href, selector, true);
  await page.screenshot({ path: directory + 'navigation-mobile.png', fullPage: true, waitForFonts: false });

  await page.setViewport({ width: 1600, height: 1000 });
  await page.goto(origin + '/human-loop/navigation-case', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.ProseMirror #navigation-paragraph');
  await active('/files-center'); await noOverflow();
  await page.evaluate(() => { window.__navigationEditor = document.querySelector('.ProseMirror'); });
  await page.click(collapse); await sidebarWidth(72); await page.click(expand); await sidebarWidth(200);
  assert.equal(await page.evaluate(() => window.__navigationEditor === document.querySelector('.ProseMirror')), true, 'The editor must remain mounted when the sidebar changes');

  // Sidebar changes resize the editor's parent without firing window.resize.
  await page.setViewport({ width: 1130, height: 844 });
  await page.click(collapse); await sidebarWidth(72);
  const resizer = await page.$eval('[aria-label="Resize AI assistant"]', element => { const box = element.getBoundingClientRect(); return { x: box.left + box.width / 2, y: box.top + box.height / 2 }; });
  await page.mouse.move(resizer.x, resizer.y); await page.mouse.down();
  await page.mouse.move(resizer.x + 450, resizer.y, { steps: 12 }); await page.mouse.up();
  assert.ok(await page.$eval('.document-assistant', element => element.getBoundingClientRect().width) > 600, 'The fixture must first enlarge the assistant before exercising the layout clamp');
  await page.click(expand); await sidebarWidth(200);
  await page.waitForFunction(() => {
    const split = document.querySelector('.document-page__split').getBoundingClientRect();
    const assistant = document.querySelector('.document-assistant').getBoundingClientRect();
    const editor = document.querySelector('.document-page__editor');
    const minimum = Number.parseFloat(getComputedStyle(editor).minWidth);
    return assistant.width <= split.width - minimum - 9 + 1;
  });
  const resized = await page.evaluate(() => {
    const split = document.querySelector('.document-page__split');
    const bounds = split.getBoundingClientRect();
    const editor = document.querySelector('.document-page__editor').getBoundingClientRect();
    return { editorRight: editor.right, splitRight: bounds.right, editorWidth: editor.width, overflow: split.scrollWidth > split.clientWidth, sameEditor: window.__navigationEditor === document.querySelector('.ProseMirror') };
  });
  assert.ok(resized.editorRight <= resized.splitRight + 1); assert.ok(resized.editorWidth >= 360);
  assert.equal(resized.overflow, false); assert.equal(resized.sameEditor, true); await noOverflow();
  await page.screenshot({ path: directory + 'navigation-editor-1130.png', fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 390, height: 640 });
  await page.click(open); await page.waitForSelector('#platform-navigation', { visible: true });
  const shortEditor = await page.evaluate(() => {
    const content = document.querySelector('.app-content').getBoundingClientRect();
    const assistant = document.querySelector('.document-assistant').getBoundingClientRect();
    const workspace = document.querySelector('.document-page__workspace').getBoundingClientRect();
    return { contentBottom: content.bottom, assistantHeight: assistant.height, workspaceHeight: workspace.height, workspaceBottom: workspace.bottom, sameEditor: window.__navigationEditor === document.querySelector('.ProseMirror') };
  });
  assert.ok(shortEditor.assistantHeight > 0); assert.ok(shortEditor.workspaceHeight >= 100, 'A short mobile viewport must retain a visible editor below the open menu');
  assert.ok(shortEditor.workspaceBottom <= shortEditor.contentBottom + 1); assert.equal(shortEditor.sameEditor, true); await noOverflow();
  await page.screenshot({ path: directory + 'navigation-editor-mobile-open.png', fullPage: true, waitForFonts: false });

  const preferenceKey = 'lunar-agent-navigation-collapsed-v1';
  await page.setViewport({ width: 1600, height: 1000 });
  await page.click(collapse); await sidebarWidth(72);
  await page.waitForFunction(key => localStorage.getItem(key) === 'true', {}, preferenceKey);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.ProseMirror #navigation-paragraph'); await sidebarWidth(72);
  assert.equal(await page.$eval(expand, element => element.getAttribute('aria-expanded')), 'false', 'Reload must restore the collapsed desktop preference');
  await active('/files-center');
  await page.click(expand); await sidebarWidth(200);
  await page.waitForFunction(key => localStorage.getItem(key) === 'false', {}, preferenceKey);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.ProseMirror #navigation-paragraph'); await sidebarWidth(200);
  assert.equal(await page.$eval(collapse, element => element.getAttribute('aria-expanded')), 'true', 'Reload must also restore the expanded desktop preference');
  await active('/files-center'); await noOverflow();

  const storagePage = await browser.newPage();
  await storagePage.setViewport({ width: 1600, height: 1000 });
  await storagePage.evaluateOnNewDocument(key => {
    const get = Storage.prototype.getItem, set = Storage.prototype.setItem;
    window.__blockedNavigationStorage = { reads: 0, writes: 0 };
    Storage.prototype.getItem = function (name) {
      if (name === key) { window.__blockedNavigationStorage.reads++; throw new DOMException('Storage blocked by navigation fixture', 'SecurityError'); }
      return get.call(this, name);
    };
    Storage.prototype.setItem = function (name, value) {
      if (name === key) { window.__blockedNavigationStorage.writes++; throw new DOMException('Storage blocked by navigation fixture', 'SecurityError'); }
      return set.call(this, name, value);
    };
  }, preferenceKey);
  storagePage.on('pageerror', error => errors.push(`Storage-disabled page: ${error.message}`));
  await storagePage.setRequestInterception(true);
  storagePage.on('request', request => { void intercept(request).catch(error => errors.push(`Storage-disabled interception: ${error.message}`)); });
  await storagePage.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await storagePage.waitForSelector('.files-center-container');
  assert.equal(await storagePage.$eval('.app-sidebar', element => element.getBoundingClientRect().width), 200, 'Blocked preference reads must fall back to expanded navigation');
  await storagePage.click(collapse);
  await storagePage.waitForFunction(() => document.querySelector('.app-sidebar').getBoundingClientRect().width === 72);
  await storagePage.click(expand);
  await storagePage.waitForFunction(() => document.querySelector('.app-sidebar').getBoundingClientRect().width === 200);
  const blocked = await storagePage.evaluate(() => window.__blockedNavigationStorage);
  assert.ok(blocked.reads > 0 && blocked.writes > 0, 'The storage failure fixture must exercise both reads and writes');
  await storagePage.close();
  assert.deepEqual(writes, [], 'Pure navigation must not request models or mutate business data');
  assert.deepEqual(unexpected, []); assert.deepEqual(errors, []);
  console.log(`App navigation passed: left sidebar, collapse/state preservation, reload preferences and blocked storage, four SPA routes, active document route, mobile push panel/Escape/focus/selection, zero model or write requests. Screenshots: ${directory}`);
} catch (error) {
  if (page) await page.screenshot({ path: directory + 'failure.png', fullPage: true, waitForFonts: false }).catch(() => {});
  writeFileSync(directory + 'diagnostics.json', JSON.stringify({ errors, writes, unexpected, requests, requestFailures }, null, 2));
  throw error;
} finally {
  try { if (browser) await browser.close(); }
  finally { await vite.close(); }
}
