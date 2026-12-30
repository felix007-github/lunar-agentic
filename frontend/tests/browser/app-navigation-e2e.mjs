import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { mkdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import puppeteer from 'puppeteer';
import { mockedEditLease } from './fixtures/edit-lease.fixture.mjs';

// Navigation is read-only. Every business request stays in this local fixture.
const directory = fileURLToPath(new URL(`../../.cache/app-navigation/${randomUUID()}/`, import.meta.url));
mkdirSync(directory, { recursive: true });
const vite = await createServer({
  root: fileURLToPath(new URL('../..', import.meta.url)),
  cacheDir: fileURLToPath(new URL('../../node_modules/.vite-e2e/app-navigation', import.meta.url)),
  optimizeDeps: { force: true },
  server: { host: '127.0.0.1', port: 0, strictPort: false },
  define: Object.fromEntries(Object.entries({
    VITE_API_URL: '/api', VITE_CORE_API_URL: '/api',
    VITE_AI_EDITOR_ENDPOINT: '/api/ai-editor/chat',
    VITE_AI_RETRIEVAL_ENDPOINT: '/api/ai-editor/retrieval',
    VITE_LEGAL_API_URL: '/api/legal',
  }).map(([key, value]) => [`import.meta.env.${key}`, JSON.stringify(value)])),
});
const errors = [], writes = [], unexpected = [], requests = [], requestFailures = [], assistantWidths = [], headerGeometries = [], editorChromeGeometries = [];
const navigationAccount = { user: { id: '0123456789abcdef0123456789abcdef', username: 'navigation-test', displayName: 'Navigation', role: 'member', documentPermission: 'edit', active: true, createdAt: '2026-12-10T00:00:00Z' } };
const reviewCase = { review_case_id: 'navigation-case', html_file_id: 'navigation-html', html_filename: 'Navigation document with a deliberately long title — '.repeat(12).trim(), created_at: '2026-11-21T00:00:00Z', update_at: '2026-11-21T00:00:00Z' };
const sourceHtml = `<!doctype html><html><body><p id="navigation-paragraph" data-anno="${'long-value-'.repeat(300)}">Navigation preserves this editor.</p>${'\n<!-- More source lines -->'.repeat(80)}${Array.from({ length: 50 }, (_, index) => `\n<p>Visible fixture passage ${index + 1}. Keyboard navigation must keep this document readable below its controls.</p>`).join('')}</body></html>`;
Object.assign(reviewCase, { html: sourceHtml, html_version: '0'.repeat(32) });
let browser, page;
let libraryUnavailable = false;
let signedIn = true;
let registrationEnabled = true;
try {
  await vite.listen();
  const origin = new URL(vite.resolvedUrls.local[0]).origin;
  browser = await puppeteer.launch({ headless: 'shell', ignoreDefaultArgs: ['--hide-scrollbars'], timeout: 120_000 });
  page = await browser.newPage();
  page.on('dialog', dialog => {
    if (dialog.type() === 'beforeunload') void dialog.accept();
    else { errors.push(`Unexpected browser dialog: ${dialog.message()}`); void dialog.dismiss(); }
  });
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
    const lease = url.origin === origin && mockedEditLease(request);
    if (lease?.id === reviewCase.review_case_id) return lease.respond(reviewCase.html_version, 'Navigation');
    const json = (body, status = 200) => request.respond({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (url.pathname.startsWith('/api/')) {
      requests.push(`${request.method()} ${url.pathname}`);
      if (request.method() === 'POST' && url.pathname === '/api/auth/session/renew') return json(navigationAccount);
      if (request.method() !== 'GET') { writes.push(`${request.method()} ${url.pathname}`); return json({ error: 'Navigation must not write or call models.' }, 500); }
      if (url.pathname === '/api/library' && libraryUnavailable) return json({ message: 'Library unavailable' }, 503);
      if (url.pathname === '/api/auth/me' && !signedIn) return json({ error: 'Not signed in' }, 401);
      if (url.pathname === '/api/risks/reminders/stream') return request.respond({ status: 204 });
      const body = new Map([
        ['/api/auth/me', navigationAccount],
        ['/api/auth/status', { setupRequired: false, registrationEnabled }],
        ['/api/auth/users', { items: [] }],
        ['/api/library', { items: [], total: 0, page: 1, size: 10, counts: { file: 0, reference: 0 } }],
        ['/api/risks', { items: [], coverage: { scanned: 0, unavailable: 0 } }],
        ['/api/risks/processed', { items: [] }],
        ['/api/risks/reminders', { count: 2 }],
        ['/api/html-documents/navigation-case', reviewCase],
        ['/api/ai-editor/documents/navigation-case/messages', { items: [], has_more: false }],
        ['/api/legal/state', { configured: false, conversations: [] }],
        ['/api/legal/ai-status', { status: 'unconfigured' }],
      ]).get(url.pathname);
      if (url.pathname === '/api/files/navigation-html/download') return request.respond({ status: 200, contentType: 'text/html; charset=utf-8', body: sourceHtml });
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

  async function noOverflow(target = page) {
    assert.equal(await target.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, 'The application must fit the viewport horizontally');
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
  async function assertFooterAlignment() {
    const aligned = await page.evaluate(() => {
      const sidebar = document.querySelector('.app-sidebar-footer').getBoundingClientRect();
      const pagination = document.querySelector('.pagination-container').getBoundingClientRect();
      return Math.abs(sidebar.top - pagination.top) < 1 && Math.abs(sidebar.bottom - pagination.bottom) < 1;
    });
    assert.ok(aligned, 'The sidebar and Data Bank pagination footers must align');
  }
  const libraryTable = '.files-center-container .ant-table-content';
  async function assertEmptyLibraryFits(label) {
    await page.waitForSelector(libraryTable + ' .ant-table-placeholder', { visible: true });
    await page.waitForSelector('.files-center-container .ant-spin-spinning', { hidden: true });
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const metrics = await page.$eval(libraryTable, viewport => {
      viewport.scrollLeft = viewport.scrollWidth;
      return { scrollLeft: viewport.scrollLeft, overflow: viewport.scrollWidth - viewport.clientWidth,
        scrollbarHeight: viewport.offsetHeight - viewport.clientHeight };
    });
    assert.deepEqual(metrics, { scrollLeft: 0, overflow: 0, scrollbarHeight: 0 }, `${label} must fit the table viewport`);
  }
  async function libraryUploadDialog() {
    const trigger = '.files-center-container .top-header wt-button';
    const dialog = '.library-upload-modal';
    await page.focus(trigger); await page.keyboard.press('Enter');
    await page.waitForSelector(dialog, { visible: true });
    await page.waitForFunction(selector => document.querySelector(selector)?.contains(document.activeElement), {}, dialog);
    assert.ok(await page.$eval(dialog, element => {
      const bounds = element.getBoundingClientRect();
      return bounds.left >= 0 && bounds.right <= innerWidth;
    }), 'The upload dialog must fit the viewport');
    await page.keyboard.press('Escape');
    await page.waitForSelector(dialog, { hidden: true });
    await page.waitForFunction(selector => document.activeElement === document.querySelector(selector), {}, trigger);
    await page.keyboard.press('Space');
    await page.waitForSelector(dialog, { visible: true });
    await page.waitForFunction(selector => document.querySelector(selector)?.contains(document.activeElement), {}, dialog);
    await page.locator(dialog + ' wt-button').filter(button => button.textContent.trim() === 'Cancel').click();
    await page.waitForSelector(dialog, { hidden: true });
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

  signedIn = false;
  registrationEnabled = false;
  const returnPath = '/assistant?conversation=pilot';
  const registrationQuery = new URLSearchParams({ next: returnPath, mode: 'register' });
  await page.goto(origin + '/login?' + registrationQuery, { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.querySelector('.auth-switch')?.textContent.includes('账号由管理员开通'));
  assert.equal(new URL(page.url()).searchParams.get('mode'), null);
  assert.equal(new URL(page.url()).searchParams.get('next'), returnPath);
  assert.equal(await page.$('#auth-switch-mode'), null);
  assert.equal(await page.$('#auth-confirm-password'), null);
  await page.waitForSelector('#auth-submit[aria-disabled="false"]');

  registrationEnabled = true;
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('#auth-switch-mode');
  await page.click('#auth-switch-mode');
  await page.waitForSelector('#auth-confirm-password');
  assert.equal(new URL(page.url()).searchParams.get('next'), returnPath);
  signedIn = true;

  await page.goto(origin + '/login', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.risk-dashboard h1', { visible: true });
  assert.equal(new URL(page.url()).pathname, '/', 'Login opens the risk dashboard by default');
  await active('/');
  assert.equal(await page.$eval('.risk-dashboard h1', heading => heading.textContent), 'Dashboard');

  for (const removed of ['/search', '/memory', '/evolution', '/agent', '/flows', '/flows?view=runs&task=retired', '/human-loop', '/human-loop/material/retired']) {
    await page.goto(origin + removed, { waitUntil: 'domcontentloaded' });
    await page.waitForSelector('.files-center-container');
    assert.equal(new URL(page.url()).pathname, '/files-center');
    assert.equal(await page.$('.app-navigation a[href="/flows"]'), null);
  }
  await page.goto(origin + '/evaluations', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.files-center-container');
  assert.equal(new URL(page.url()).pathname, '/files-center', 'The removed evaluation route falls back to the file center');
  assert.equal(await page.$eval('.app-navigation a[href="/files-center"]', link => link.getAttribute('aria-label')), 'Data Bank');
  assert.equal(await page.$eval('.app-navigation a[href="/assistant"]', link => link.getAttribute('aria-label')), 'Assistant');
  assert.equal(await page.$eval('.app-navigation a[href="/"]', link => link.getAttribute('aria-label')), 'Dashboard');
  await page.waitForSelector('.app-navigation a[href="/"] .app-navigation-reminders', { visible: true });
  assert.equal(await page.$eval('.app-navigation-reminders', badge => badge.textContent), '2');
  assert.equal(await page.$eval('.app-brand', link => link.getAttribute('href')), '/');
  await Promise.all([
    page.waitForSelector('.app-brand wt-icon-dashboard svg'),
    page.waitForSelector('.app-navigation a[href="/"] wt-icon-dashboard svg'),
    page.waitForSelector('.app-navigation a[href="/files-center"] wt-icon-article svg'),
    page.waitForSelector('.app-navigation a[href="/assistant"] wt-icon-tips svg'),
    page.waitForSelector('.app-navigation-collapse wt-icon-left_panel_close svg'),
  ]);
  const iconSizes = await page.$$eval('.app-navigation .app-navigation-icon wt-icon svg', icons =>
    icons.map(icon => {
      const { width, height } = icon.getBoundingClientRect();
      return [width, height];
    }),
  );
  assert.deepEqual(iconSizes, [[18, 18], [18, 18], [18, 18]]);
  await assertEmptyLibraryFits('An empty Data Bank');
  libraryUnavailable = true;
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.files-center-container .library-feedback[role="alert"]', { visible: true });
  await assertEmptyLibraryFits('A Data Bank with a 503 response and no rows');
  libraryUnavailable = false;
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.files-center-container');
  await page.evaluate(() => { window.__platformNavigationMarker = 'same-react-document'; window.__navigationContent = document.querySelector('.files-center-container'); });
  await sidebarWidth(200);
  assert.deepEqual(await page.$$eval('.app-navigation a', elements => elements.map(element => element.getAttribute('href'))), ['/', '/assistant', '/files-center', '/users']);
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
  await assertFooterAlignment();
  await libraryUploadDialog();
  await page.screenshot({ path: directory + 'navigation-desktop.png', fullPage: true, waitForFonts: false });
  const collapse = '[aria-label="Collapse sidebar"]', expand = '[aria-label="Expand sidebar"]';
  assert.equal(await page.$eval(collapse, element => element.getAttribute('aria-controls')), 'platform-navigation');
  assert.equal(await page.$eval(collapse, element => element.getAttribute('aria-expanded')), 'true');
  const footerIconLeft = () => page.$eval('.app-navigation-collapse .app-navigation-icon', icon => icon.getBoundingClientRect().left);
  const expandedIconLeft = await footerIconLeft();
  assert.match(await page.$eval('.app-sidebar', element => getComputedStyle(element).transitionProperty), /flex-basis/);
  await page.click(collapse); await sidebarWidth(72);
  await page.waitForSelector(expand + ' wt-icon-left_panel_open svg');
  await assertFooterAlignment();
  assert.equal(await footerIconLeft(), expandedIconLeft);
  assert.equal(await page.$eval(expand, element => element.getAttribute('aria-expanded')), 'false');
  assert.equal(await page.evaluate(() => window.__navigationContent === document.querySelector('.files-center-container')), true, 'Collapsing must retain the mounted business page');
  await page.click(expand); await sidebarWidth(200);
  assert.equal(await page.evaluate(() => window.__navigationContent === document.querySelector('.files-center-container')), true);
  await page.emulateMediaFeatures([{ name: 'prefers-reduced-motion', value: 'reduce' }]);
  assert.equal(await page.$eval('.app-sidebar', element => getComputedStyle(element).transitionDuration), '0s');
  await page.emulateMediaFeatures([]);
  await navigate('/assistant', '.assistant-page');
  await page.waitForSelector('.assistant-page textarea:not(:disabled)');
  await page.type('.assistant-page textarea', '保留尚未发送的问题');
  await page.click(collapse); await sidebarWidth(72); await page.click(expand); await sidebarWidth(200);
  assert.equal(await page.$eval('.assistant-page textarea', element => element.value), '保留尚未发送的问题');

  await page.setViewport({ width: 901, height: 844 });
  await page.waitForSelector(collapse, { visible: true }); await sidebarWidth(200);
  await page.setViewport({ width: 900, height: 844 });
  await page.waitForSelector('[aria-label="打开导航"]', { visible: true });
  await sameDocument();
  await page.setViewport({ width: 390, height: 844 });
  const open = '[aria-label="打开导航"]', close = '[aria-label="关闭导航"]';
  await page.waitForSelector(open, { visible: true });
  await page.waitForSelector(open + ' wt-icon-burgermenu svg');
  await page.waitForSelector('#platform-navigation', { hidden: true });
  await noOverflow();
  assert.equal(await page.$eval(open, element => element.getAttribute('aria-controls')), 'platform-navigation');
  const closedTop = await page.$eval('.app-content', element => element.getBoundingClientRect().top);
  await page.click('#history-toggle');
  await page.waitForSelector('.assistant-page .sidebar.open', { visible: true });
  async function drawerBelowNavigation() {
    const geometry = await page.evaluate(() => {
      const sidebar = document.querySelector('.app-sidebar').getBoundingClientRect();
      const drawer = document.querySelector('.assistant-page .sidebar.open').getBoundingClientRect();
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
  await page.waitForSelector(close + ' wt-icon-clear svg');
  assert.equal(await page.$eval(close, element => element.getAttribute('aria-expanded')), 'true');
  const panel = await page.evaluate(() => {
    const nav = document.querySelector('#platform-navigation'), box = nav.getBoundingClientRect();
    const links = [...nav.querySelectorAll('a')].map(element => element.getBoundingClientRect());
    return { contentTop: document.querySelector('.app-content').getBoundingClientRect().top, navBottom: box.bottom, modal: Boolean(nav.closest('[role="dialog"]')), vertical: links.every((link, index) => index === 0 || link.top >= links[index - 1].bottom) };
  });
  assert.ok(panel.contentTop > closedTop); assert.ok(panel.contentTop >= panel.navBottom - 1);
  assert.equal(panel.modal, false); assert.equal(panel.vertical, true); await noOverflow();
  await drawerBelowNavigation();
  assert.equal(await page.$eval('.assistant-page textarea', element => element.value), '保留尚未发送的问题', 'Opening the mobile panel must retain the page state');
  await page.screenshot({ path: directory + 'navigation-mobile-open.png', fullPage: true, waitForFonts: false });
  await page.focus('.app-navigation a[href="/assistant"]'); await page.keyboard.press('Escape');
  await page.waitForSelector(open, { visible: true }); await page.waitForSelector('#platform-navigation', { hidden: true });
  assert.equal(await page.$eval(open, element => element === document.activeElement), true, 'Escape returns focus to the navigation toggle');
  await page.click(open); await page.click(close); await page.waitForSelector('#platform-navigation', { hidden: true });
  await navigate('/users', '.user-management-page', true);
  await navigate('/assistant', '.assistant-page', true);
  await navigate('/files-center', '.files-center-container', true);
  assert.ok(await page.$eval(libraryTable, viewport => {
    viewport.scrollLeft = viewport.scrollWidth;
    return viewport.scrollLeft > 0;
  }), 'Narrow screens must retain access to the remaining table headers');
  await libraryUploadDialog();
  await page.screenshot({ path: directory + 'navigation-mobile.png', fullPage: true, waitForFonts: false });

  const preferenceKey = 'lunar-agent-navigation-collapsed-v1';
  await page.setViewport({ width: 1600, height: 1000 });
  await page.click(collapse); await sidebarWidth(72);
  await page.waitForFunction(key => localStorage.getItem(key) === 'true', {}, preferenceKey);
  await page.goto(origin + '/human-loop/navigation-case', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.ProseMirror #navigation-paragraph');
  await page.waitForFunction(title => document.title.includes(title), {}, reviewCase.html_filename);
  async function editorHeader(target) {
    const geometry = await target.$eval('.document-page__content-title', header => {
      const close = header.querySelector('button[aria-label="Close document"]');
      const title = header.querySelector('strong');
      const controls = header.querySelector('.document-page__header-controls');
      const assistantHeader = document.querySelector('.assistant-panel__header');
      const assistantTitle = assistantHeader.querySelector('.assistant-panel__title strong');
      const workspaceTop = header.closest('.document-page__workspace').getBoundingClientRect().top;
      const assistant = assistantHeader.closest('.assistant-panel');
      const assistantBounds = assistant.getBoundingClientRect();
      const assistantTop = assistantBounds.top;
      const pdfAction = controls.querySelector('[aria-label*="PDF"]');
      const save = [...controls.querySelectorAll('wt-button')].find(button => button.textContent.trim() === 'Save');
      const box = element => { const value = element.getBoundingClientRect(); return { left: value.left, right: value.right, top: value.top, bottom: value.bottom, width: value.width, height: value.height }; };
      const bounds = box(close);
      return {
        viewport: innerWidth, header: box(header), close: bounds, title: box(title), controls: box(controls),
        assistantHeader: box(assistantHeader), assistantTitle: box(assistantTitle), workspaceTop, assistantTop,
        assistantBottom: assistantBounds.bottom, messages: box(assistant.querySelector('.ai-edit-assistant__messages')), composer: box(assistant.querySelector('.ai-edit-assistant__composer')),
        firstChild: header.firstElementChild === close, closeCount: header.querySelectorAll('[aria-label="Close document"]').length,
        buttonType: close.type, tooltip: close.title, icon: Boolean(close.querySelector('svg')),
        textButtons: [...header.querySelectorAll('button, wt-button')].filter(button => button.textContent.trim() === 'Close').length,
        reachable: document.elementFromPoint(bounds.left + bounds.width / 2, bounds.top + bounds.height / 2)?.closest('button') === close,
        titleText: title.textContent, truncated: title.scrollWidth > title.clientWidth, ellipsis: getComputedStyle(title).textOverflow,
        pdfAction: Boolean(pdfAction), save: Boolean(save), saveBox: save && box(save),
      };
    });
    headerGeometries.push(geometry);
    assert.ok(Math.abs((geometry.header.top - geometry.workspaceTop) - (geometry.assistantHeader.top - geometry.assistantTop)) < 1, 'Editor and assistant headers must have equal top insets');
    assert.ok(Math.abs(geometry.header.height - geometry.assistantHeader.height) < 1, 'Editor and assistant headers must have equal heights');
    assert.ok(Math.abs(geometry.messages.top - geometry.assistantTop) < 1, 'The message scroll region must extend behind the assistant header');
    assert.ok(Math.abs(geometry.composer.bottom - geometry.assistantBottom) < 1, 'The composer must stay at the bottom of the assistant');
    assert.ok(Math.abs((geometry.title.top + geometry.title.height / 2 - geometry.workspaceTop) - (geometry.assistantTitle.top + geometry.assistantTitle.height / 2 - geometry.assistantTop)) < 1, 'Editor and assistant titles must align vertically');
    assert.equal(geometry.firstChild, true, 'The close icon must be the first header control before the document title');
    assert.equal(geometry.closeCount, 1); assert.equal(geometry.buttonType, 'button');
    assert.equal(geometry.tooltip, 'Close document'); assert.equal(geometry.icon, true);
    assert.equal(geometry.textButtons, 0, 'The old Close text button must not be duplicated on the right');
    assert.equal(geometry.reachable, true, 'A long title must not cover the close icon');
    assert.ok(geometry.close.width >= 28 && geometry.close.height >= 28);
    assert.ok(geometry.close.left >= geometry.header.left && geometry.close.right <= geometry.title.left + 1);
    assert.ok(geometry.title.right <= geometry.controls.left + 1);
    assert.equal(geometry.titleText, reviewCase.html_filename); assert.equal(geometry.truncated, true);
    assert.equal(geometry.ellipsis, 'ellipsis');
    assert.equal(geometry.pdfAction, false, 'An HTML workspace should only offer actions for its own document');
    assert.equal(geometry.save, true);
    assert.ok(geometry.saveBox.right <= geometry.header.right + 1, 'Save must fit on the right at desktop and mobile widths');
  }
  async function documentChrome(target = page) {
    const geometry = await target.$eval('.document-page__workspace', workspace => {
      const box = element => { const rect = element.getBoundingClientRect(); return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom, width: rect.width, height: rect.height }; };
      const pane = workspace.querySelector('.html-editor__pane--active');
      const toolbar = workspace.querySelector('.document-editor-toolbar');
      const tools = toolbar.querySelector('.document-editor-toolbar__tools');
      const format = toolbar.querySelector('.html-editor__code-format');
      const style = getComputedStyle(toolbar);
      return {
        viewport: innerWidth, pane: pane.className, workspace: box(workspace), header: box(workspace.querySelector('.document-page__content-title')),
        toolbar: box(toolbar), modes: box(toolbar.querySelector('#document-editor-view-tabs')), tools: tools && box(tools),
        contentRight: toolbar.getBoundingClientRect().right - Number.parseFloat(style.paddingRight) - Number.parseFloat(style.borderRightWidth),
        scroller: box(pane.querySelector('.ProseMirror, .cm-scroller, .html-preview__document')),
        raw: pane.classList.contains('html-editor__code'), format: format && box(format),
        formatCount: workspace.querySelectorAll('.html-editor__code-format').length,
        formatInTools: Boolean(format?.closest('.document-editor-toolbar__tools[aria-label="Source formatting"]')),
        sourceBodyToolbars: workspace.querySelectorAll('.html-editor__code .html-editor__code-toolbar').length,
      };
    });
    editorChromeGeometries.push(geometry);
    assert.ok(Math.abs(geometry.scroller.top - geometry.workspace.top) < 1, 'Each document viewport must extend behind its header and toolbar');
    assert.ok(geometry.scroller.bottom <= geometry.workspace.bottom + 1);
    assert.ok(Math.abs(geometry.toolbar.left - geometry.header.left) < 1 && Math.abs(geometry.toolbar.right - geometry.header.right) < 1, 'The toolbar must fill the same row width as the document header');
    assert.ok(Math.abs(geometry.toolbar.height - geometry.header.height) < 1, 'Editing controls and modes must remain in one header-height row');
    assert.ok(Math.abs(geometry.modes.right - geometry.contentRight) < 1, 'Editor modes must remain at the right edge of the toolbar');
    if (geometry.tools) {
      assert.ok(geometry.tools.width > 0 && geometry.tools.left < geometry.modes.left, 'Editing controls must retain a usable scroll area on the left');
      assert.ok(geometry.tools.right <= geometry.modes.left + 1, 'Editing controls must not cover the mode switcher');
    }
    if (geometry.raw) {
      assert.equal(geometry.formatCount, 1, 'Raw mode must expose one Format action');
      assert.equal(geometry.formatInTools, true, 'Format must use the main toolbar source-formatting tools slot');
      assert.equal(geometry.sourceBodyToolbars, 0, 'Raw mode must not retain a separate source-body toolbar');
      assert.ok(geometry.format.left >= geometry.tools.left - 1 && geometry.format.right <= geometry.tools.right + 1 && geometry.format.right <= geometry.modes.left, 'Format must fit on the left without obscuring editor modes');
    }
    await noOverflow(target);
  }
  async function caretBelowChrome(selector) {
    await page.waitForFunction(contentSelector => {
      const content = document.querySelector(contentSelector);
      const selection = document.getSelection();
      if (!content) return false;
      let caret;
      if (selection?.focusNode && content.contains(selection.focusNode)) {
        const range = document.createRange();
        range.setStart(selection.focusNode, selection.focusOffset); range.collapse(true);
        caret = range.getBoundingClientRect();
        // Native selection points at the empty .cm-line itself at source EOF.
        if (caret.height <= 0 && selection.focusNode instanceof Element && selection.focusNode.matches('.cm-line') && !selection.focusNode.textContent) {
          caret = selection.focusNode.getBoundingClientRect();
        }
      }
      if (!caret || caret.height <= 0) {
        // CodeMirror's terminal empty line has no native Range rectangle.
        const cursor = [...(content.closest('.cm-editor')?.querySelectorAll('.cm-cursor-primary, .cm-cursor') ?? [])]
          .find(element => getComputedStyle(element).visibility !== 'hidden');
        if (cursor) caret = cursor.getBoundingClientRect();
      }
      if (!caret || caret.height <= 0) return false;
      const pane = content.closest('.html-editor__pane');
      const scroller = pane.querySelector('.ProseMirror, .cm-scroller');
      const toolbar = content.closest('.document-page__editor').querySelector('.document-editor-toolbar').getBoundingClientRect();
      const viewport = scroller.getBoundingClientRect();
      const format = pane.querySelector('.html-editor__code-toolbar')?.getBoundingClientRect();
      const safeTop = Math.max(viewport.top, toolbar.bottom + 10, format?.bottom ?? 0);
      return caret.top >= safeTop - 1 && caret.bottom <= viewport.bottom + 1;
    }, { timeout: 5_000 }, selector).catch(async error => {
      const diagnostic = await page.evaluate(contentSelector => {
        const content = document.querySelector(contentSelector);
        const selection = document.getSelection();
        const box = element => {
          if (!element) return undefined;
          const { top, bottom, left, right, height } = element.getBoundingClientRect();
          return { top, bottom, left, right, height };
        };
        const range = document.createRange();
        if (selection?.focusNode) { range.setStart(selection.focusNode, selection.focusOffset); range.collapse(true); }
        return {
          selector: contentSelector, active: document.activeElement?.className,
          focus: selection?.focusNode?.parentElement?.className, focusOffset: selection?.focusOffset,
          contained: Boolean(selection?.focusNode && content.contains(selection.focusNode)),
          range: box(range), toolbar: box(document.querySelector('.document-editor-toolbar')),
          scroller: box(content.closest('.html-editor__pane').querySelector('.ProseMirror, .cm-scroller')),
          cursors: [...(content.closest('.cm-editor')?.querySelectorAll('.cm-cursor-primary, .cm-cursor') ?? [])].map(cursor => ({ rect: box(cursor), visibility: getComputedStyle(cursor).visibility })),
        };
      }, selector);
      throw new Error(`Caret visibility failed: ${JSON.stringify(diagnostic)}`, { cause: error });
    });
  }
  async function keyboardDocumentStart(selector, scroller) {
    await page.focus(selector);
    await page.keyboard.down('Control'); await page.keyboard.press('End'); await page.keyboard.up('Control');
    await page.waitForFunction(scrollSelector => document.querySelector(scrollSelector).scrollTop > 0, {}, scroller);
    await caretBelowChrome(selector);
    await page.keyboard.down('Control'); await page.keyboard.press('Home'); await page.keyboard.up('Control');
    await caretBelowChrome(selector);
    await page.keyboard.press('ArrowUp'); await caretBelowChrome(selector);
  }
  async function editorWithoutPlatformNavigation(target = page) {
    assert.equal((await target.$$('.app-sidebar, #platform-navigation, .app-mobile-navigation-toggle')).length, 0, 'The document workspace must not render global desktop or mobile navigation');
    const bounds = await target.$eval('.app-content', element => {
      const box = element.getBoundingClientRect();
      return { left: box.left, top: box.top, right: box.right, bottom: box.bottom, width: innerWidth, height: innerHeight };
    });
    assert.equal(bounds.left, 0); assert.equal(bounds.top, 0);
    assert.ok(Math.abs(bounds.right - bounds.width) < 2, 'The document workspace must use the full viewport width');
    assert.ok(Math.abs(bounds.bottom - bounds.height) < 2, 'No mobile navigation space may remain above the document');
    await editorHeader(target);
    await documentChrome(target);
  }
  await editorWithoutPlatformNavigation();
  const changeEditorView = async (label, selector) => {
    await page.evaluate(value => {
      const tab = [...document.querySelectorAll('.wt-tab-bar-item')].find(item => item.textContent.trim() === value);
      if (!tab) throw new Error(`Missing editor view: ${value}`);
      tab.click();
    }, label);
    await page.waitForSelector(selector, { visible: true });
    await page.waitForSelector('#document-editor-view-tabs[aria-busy="false"]');
    await documentChrome();
  };
  const rawScroller = '.html-editor__code.html-editor__pane--active .cm-scroller';
  await changeEditorView('Raw Editor', rawScroller);
  await page.waitForFunction(selector => {
    const scroller = document.querySelector(selector);
    return scroller.scrollWidth > scroller.clientWidth + 200;
  }, {}, rawScroller);
  const scrollbar = await page.$eval(rawScroller, scroller => {
    const { offsetHeight, clientHeight, clientWidth, scrollWidth } = scroller;
    const box = scroller.getBoundingClientRect();
    const height = offsetHeight - clientHeight;
    return { height, x: box.left + clientWidth ** 2 / scrollWidth / 2, y: box.bottom - height / 2 };
  });
  assert.ok(scrollbar.height > 0, 'The wide source line needs a visible native horizontal scrollbar');
  await page.mouse.move(scrollbar.x, scrollbar.y);
  await page.mouse.down();
  await page.mouse.move(scrollbar.x + 100, scrollbar.y, { steps: 5 });
  await page.mouse.up();
  await page.waitForFunction(selector => document.querySelector(selector).scrollLeft > 50, {}, rawScroller);
  const readLongSourceLine = () => page.$$eval(`${rawScroller} .cm-line`, lines => {
    const line = lines.find(element => element.textContent.includes('long-value-'));
    return line && { text: line.textContent, height: line.getBoundingClientRect().height };
  });
  const sourceLine = await readLongSourceLine();
  assert.ok(sourceLine, 'The original long HTML line must be rendered');
  await page.focus(`${rawScroller} .cm-content`);
  const toggleWordWrap = async () => {
    await page.keyboard.down('Alt');
    await page.keyboard.press('z');
    await page.keyboard.up('Alt');
  };
  await toggleWordWrap();
  await page.waitForFunction(selector => {
    const scroller = document.querySelector(selector);
    return scroller.scrollWidth <= scroller.clientWidth + 1;
  }, {}, rawScroller);
  const wrappedSourceLine = await readLongSourceLine();
  assert.ok(wrappedSourceLine.height > sourceLine.height * 2, 'Alt+Z wraps the long line visually');
  assert.equal(wrappedSourceLine.text, sourceLine.text, 'Word wrap must not insert newlines in the HTML');
  await toggleWordWrap();
  await page.waitForFunction(selector => {
    const scroller = document.querySelector(selector);
    return scroller.scrollWidth > scroller.clientWidth + 200 && scroller.offsetHeight > scroller.clientHeight;
  }, {}, rawScroller);
  assert.deepEqual(await readLongSourceLine(), sourceLine, 'Alt+Z restores the single-line display and scrollbar');
  const editorBars = () => page.$$eval('.document-page__content-title, .document-editor-toolbar', bars =>
    bars.map(bar => {
      const { top, bottom } = bar.getBoundingClientRect();
      return { top, bottom, shadow: getComputedStyle(bar).boxShadow };
    }));
  const barsBeforeScroll = await editorBars();
  assert.equal(barsBeforeScroll.length, 2);
  assert.ok(barsBeforeScroll.every(bar => bar.shadow !== 'none'), 'Both editor bars must have a floating surface');
  await page.$eval(rawScroller, scroller => { scroller.scrollTop = 300; });
  await page.waitForFunction(selector => document.querySelector(selector).scrollTop > 50, {}, rawScroller);
  assert.deepEqual(await editorBars(), barsBeforeScroll, 'Both editor bars must stay in place while the HTML scrolls');
  await documentChrome();
  await keyboardDocumentStart(`${rawScroller} .cm-content`, rawScroller);
  const rawFirstLine = await page.$eval(rawScroller, scroller => {
    const line = scroller.querySelector('.cm-line').getBoundingClientRect();
    const gutter = [...scroller.querySelectorAll('.cm-gutterElement')].find(element => element.textContent.trim() === '1' && getComputedStyle(element).visibility !== 'hidden');
    return { lineTop: line.top, gutterTop: gutter?.getBoundingClientRect().top };
  });
  assert.ok(Number.isFinite(rawFirstLine.gutterTop) && Math.abs(rawFirstLine.lineTop - rawFirstLine.gutterTop) < 1, 'Raw line numbers must align after reserving document chrome space');
  await changeEditorView('Preview', '.html-editor__preview.html-editor__pane--active .html-preview__document');
  await page.$eval('.html-preview__document', scroller => { scroller.scrollTop = 0; });
  assert.ok(await page.$eval('.html-preview__document', scroller => scroller.firstElementChild.getBoundingClientRect().top >= document.querySelector('.document-editor-toolbar').getBoundingClientRect().bottom), 'Preview must show its first section below the floating toolbar');
  await noOverflow();
  await changeEditorView('Rich Text Editor', '.html-editor__lunar.html-editor__pane--active .ProseMirror.app-overlay-scrollbar-native-hidden');
  const richScroller = '.html-editor__lunar.html-editor__pane--active .ProseMirror';
  await keyboardDocumentStart(richScroller, richScroller);
  const assistantWidth = () => page.$eval('.document-assistant', element => element.getBoundingClientRect().width);
  async function rightAssistant() {
    const geometry = await page.evaluate(() => {
      const split = document.querySelector('.document-page__split');
      const editor = split.querySelector('.document-page__workspace').getBoundingClientRect();
      const separator = split.querySelector('[aria-label="Resize AI assistant"]').getBoundingClientRect();
      const assistant = split.querySelector('.document-assistant').getBoundingClientRect();
      return { order: [...split.children].map(element => element.matches('.document-page__workspace') ? 'editor' : element.matches('.document-assistant') ? 'assistant' : 'separator'), editorRight: editor.right, separatorLeft: separator.left, separatorRight: separator.right, assistantLeft: assistant.left, assistantRight: assistant.right, splitRight: split.getBoundingClientRect().right };
    });
    assert.deepEqual(geometry.order, ['editor', 'separator', 'assistant']);
    // The shared separator's 2px hit area overlaps the editor edge.
    assert.ok(geometry.editorRight <= geometry.separatorRight + 1);
    assert.ok(geometry.separatorRight <= geometry.assistantLeft + 1);
    assert.ok(geometry.assistantRight <= geometry.splitRight + 1, 'The assistant must fit on the editor\'s right');
  }
  async function dragAssistant(distance) {
    const expected = await page.evaluate(delta => {
      const width = document.querySelector('.document-assistant').getBoundingClientRect().width;
      const available = document.querySelector('.document-page__split').getBoundingClientRect().width;
      const minimum = Number.parseFloat(getComputedStyle(document.querySelector('.document-page__editor')).minWidth);
      return Math.max(300, Math.min(700, available - minimum - 9, width - delta));
    }, distance);
    const point = await page.$eval('[aria-label="Resize AI assistant"]', element => { const box = element.getBoundingClientRect(); return { x: box.left + box.width / 2, y: box.top + box.height / 2 }; });
    await page.mouse.move(point.x, point.y); await page.mouse.down();
    await page.mouse.move(point.x + distance, point.y, { steps: 12 }); await page.mouse.up();
    await page.waitForFunction(width => Math.abs(document.querySelector('.document-assistant').getBoundingClientRect().width - width) < 2 && !document.querySelector('.document-page__split--resizing'), {}, expected);
    assistantWidths.push({ operation: `drag ${distance}`, expected, actual: await assistantWidth() });
  }
  await rightAssistant();
  await page.screenshot({ path: directory + 'navigation-editor-default.png', fullPage: true, waitForFonts: false });
  const initialAssistantWidth = await assistantWidth();
  await dragAssistant(-80);
  const enlargedAssistantWidth = await assistantWidth();
  assert.ok(enlargedAssistantWidth > initialAssistantWidth + 60, 'Dragging left must enlarge the right-hand assistant');
  await dragAssistant(50);
  const reducedAssistantWidth = await assistantWidth();
  assert.ok(reducedAssistantWidth < enlargedAssistantWidth - 30, 'Dragging right must shrink the right-hand assistant');
  await page.focus('[aria-label="Resize AI assistant"]'); await page.keyboard.press('ArrowLeft');
  await page.waitForFunction(width => Math.abs(document.querySelector('.document-assistant').getBoundingClientRect().width - width - 16) < 2, {}, reducedAssistantWidth);
  assistantWidths.push({ operation: 'ArrowLeft', before: reducedAssistantWidth, actual: await assistantWidth() });
  assert.ok(await assistantWidth() > reducedAssistantWidth, 'ArrowLeft must enlarge the assistant');
  await page.keyboard.press('ArrowRight');
  assistantWidths.push({ operation: 'ArrowRight dispatched', actual: await assistantWidth() });
  await page.waitForFunction(width => Math.abs(document.querySelector('.document-assistant').getBoundingClientRect().width - width) < 2, {}, reducedAssistantWidth);
  assert.ok(Math.abs(await assistantWidth() - reducedAssistantWidth) < 2, 'ArrowRight must shrink the assistant');
  const assistantPreference = 'lunar-agent-document-assistant-width-v1';
  await page.waitForFunction(({ key, width }) => Math.abs(Number(localStorage.getItem(key)) - width) < 2, {}, { key: assistantPreference, width: reducedAssistantWidth });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.ProseMirror #navigation-paragraph');
  const discardLayoutDraft = await page.waitForFunction(() => [...document.querySelectorAll('wt-button')].find(button => button.textContent.trim() === '放弃草稿'));
  await discardLayoutDraft.asElement().click();
  await discardLayoutDraft.dispose();
  await page.waitForFunction(() => !document.body.textContent.includes('发现未保存的本机草稿'));
  await editorWithoutPlatformNavigation();
  assert.ok(Math.abs(await assistantWidth() - reducedAssistantWidth) < 2, 'Reload must preserve the existing assistant-width preference');
  assert.equal(await page.evaluate(key => localStorage.getItem(key), preferenceKey), 'true', 'Entering or reloading the editor must retain the hidden navigation preference');
  await rightAssistant();
  await page.screenshot({ path: directory + 'navigation-editor-desktop.png', fullPage: true, waitForFonts: false });
  await page.evaluate(() => {
    window.__navigationEditor = document.querySelector('.ProseMirror');
    window.__platformNavigationMarker = 'same-react-document';
  });

  // With no global sidebar, only a real viewport resize reduces available width.
  await dragAssistant(-450);
  assert.ok(await page.$eval('.document-assistant', element => element.getBoundingClientRect().width) > 600, 'The fixture must first enlarge the assistant before exercising the layout clamp');
  const wideAssistantWidth = await assistantWidth();
  await page.setViewport({ width: 1130, height: 844 });
  await editorWithoutPlatformNavigation(); await rightAssistant();
  await page.setViewport({ width: 1001, height: 844 });
  await page.waitForFunction(() => {
    const split = document.querySelector('.document-page__split').getBoundingClientRect();
    const assistant = document.querySelector('.document-assistant').getBoundingClientRect();
    const editor = document.querySelector('.document-page__editor');
    const minimum = Number.parseFloat(getComputedStyle(editor).minWidth);
    return assistant.width <= split.width - minimum - 9 + 1;
  });
  assert.ok(await assistantWidth() < wideAssistantWidth - 20, 'Narrowing the window must clamp the assistant before the mobile breakpoint');
  const resized = await page.evaluate(() => {
    const split = document.querySelector('.document-page__split');
    const bounds = split.getBoundingClientRect();
    const editor = document.querySelector('.document-page__editor').getBoundingClientRect();
    return { editorRight: editor.right, splitRight: bounds.right, editorWidth: editor.width, overflow: split.scrollWidth > split.clientWidth, sameEditor: window.__navigationEditor === document.querySelector('.ProseMirror') };
  });
  assert.ok(resized.editorRight <= resized.splitRight + 1); assert.ok(resized.editorWidth >= 360);
  assert.equal(resized.overflow, false); assert.equal(resized.sameEditor, true); await rightAssistant(); await editorWithoutPlatformNavigation();
  await page.screenshot({ path: directory + 'navigation-editor-resized.png', fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 390, height: 640 });
  async function mobileEditorFirst() {
    const order = await page.evaluate(() => {
      const workspace = document.querySelector('.document-page__workspace').getBoundingClientRect();
      const assistant = document.querySelector('.document-assistant').getBoundingClientRect();
      return { editorBottom: workspace.bottom, assistantTop: assistant.top, assistantBottom: assistant.bottom, contentBottom: document.querySelector('.app-content').getBoundingClientRect().bottom };
    });
    assert.ok(order.editorBottom <= order.assistantTop + 1, 'Mobile must place the editor above the assistant');
    assert.ok(order.assistantBottom <= order.contentBottom + 1); await editorWithoutPlatformNavigation();
  }
  await mobileEditorFirst();
  await keyboardDocumentStart(richScroller, richScroller);
  await changeEditorView('Raw Editor', rawScroller);
  await keyboardDocumentStart(`${rawScroller} .cm-content`, rawScroller);
  await changeEditorView('Preview', '.html-editor__preview.html-editor__pane--active .html-preview__document');
  await changeEditorView('Rich Text Editor', richScroller);
  await page.setViewport({ width: 390, height: 540 });
  const shortEditor = await page.evaluate(() => {
    const content = document.querySelector('.app-content').getBoundingClientRect();
    const assistant = document.querySelector('.document-assistant').getBoundingClientRect();
    const workspace = document.querySelector('.document-page__workspace').getBoundingClientRect();
    return { contentBottom: content.bottom, assistantHeight: assistant.height, workspaceHeight: workspace.height, workspaceBottom: workspace.bottom, sameEditor: window.__navigationEditor === document.querySelector('.ProseMirror') };
  });
  assert.ok(shortEditor.assistantHeight > 0); assert.ok(shortEditor.workspaceHeight >= 100, 'A short mobile viewport must retain a visible editor and assistant');
  assert.ok(shortEditor.workspaceBottom <= shortEditor.contentBottom + 1); assert.equal(shortEditor.sameEditor, true); await mobileEditorFirst();
  await page.screenshot({ path: directory + 'navigation-editor-mobile.png', fullPage: true, waitForFonts: false });

  await page.setViewport({ width: 1600, height: 1000 });
  await editorWithoutPlatformNavigation();
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.files-center-container', { visible: true });
  await page.evaluate(() => {
    window.__platformNavigationMarker = 'same-react-document';
    window.__navigationContent = document.querySelector('.files-center-container');
  });
  await sameDocument(); await sidebarWidth(72); await active('/files-center');
  const existingTargets = new Set(browser.targets());
  const openedTarget = browser.waitForTarget(target => target.type() === 'page' && !existingTargets.has(target), { timeout: 30_000 });
  // Open only about:blank until interception is installed, so a new tab cannot
  // race the local fixture and accidentally reach a configured business API.
  await page.evaluate(() => { window.open('about:blank', '_blank', 'noopener,noreferrer'); });
  const editorTab = await (await openedTarget).page();
  assert.ok(editorTab, 'window.open must create the actual editor child tab');
  editorTab.setDefaultTimeout(30_000);
  editorTab.setDefaultNavigationTimeout(120_000);
  await editorTab.setViewport({ width: 1600, height: 1000 });
  editorTab.on('pageerror', error => errors.push(`Editor child tab: ${error.message}`));
  editorTab.on('requestfailed', request => {
    requestFailures.push({ tab: 'editor', url: request.url(), error: request.failure()?.errorText });
    if (request.failure()?.errorText !== 'net::ERR_ABORTED') errors.push(`Editor child tab: ${request.url()}: ${request.failure()?.errorText}`);
  });
  await editorTab.setRequestInterception(true);
  editorTab.on('request', request => { void intercept(request).catch(error => errors.push(`Editor child interception: ${error.message}`)); });
  await editorTab.goto(origin + '/human-loop/navigation-case', { waitUntil: 'domcontentloaded' });
  await editorTab.waitForSelector('.ProseMirror[contenteditable="true"] #navigation-paragraph');
  await editorWithoutPlatformNavigation(editorTab);
  assert.equal(await editorTab.evaluate(() => window.opener), null, 'The child must retain the real noopener window.open behavior');
  await editorTab.evaluate(() => { window.__navigationEditor = document.querySelector('.ProseMirror'); });
  let closeEvents = 0;
  editorTab.on('close', () => { closeEvents++; });
  await editorTab.click('.ProseMirror #navigation-paragraph');
  await editorTab.keyboard.press('End');
  await editorTab.keyboard.type(' Unsaved navigation test.');
  await editorTab.waitForFunction(() => document.querySelector('[aria-label="文档保存状态"]')?.textContent.includes('未保存'));
  await editorTab.click('[aria-label="Close document"]');
  await editorTab.waitForSelector('.ant-modal-footer wt-button:first-child', { visible: true });
  assert.equal(await editorTab.$eval('.ant-modal-footer wt-button:first-child', element => element.textContent.trim()), '继续编辑');
  await editorTab.locator('.ant-modal-footer wt-button:first-child').click();
  await editorTab.waitForSelector('.ant-modal-content', { hidden: true });
  assert.equal(editorTab.isClosed(), false, 'Cancelling Close must keep the original editor tab open');
  assert.equal(closeEvents, 0);
  assert.equal(await editorTab.evaluate(() => window.__navigationEditor === document.querySelector('.ProseMirror')), true, 'Cancelling Close must retain the mounted editor');
  await editorTab.click('[aria-label="Close document"]');
  await editorTab.waitForSelector('.ant-modal-footer wt-button', { visible: true });
  const editorClosed = new Promise((resolve, reject) => {
    editorTab.once('close', resolve);
    AbortSignal.timeout(30_000).addEventListener('abort', () => reject(new Error('The editor tab did not close after confirmation')), { once: true });
  });
  const leave = await editorTab.waitForFunction(() => [...document.querySelectorAll('.ant-modal-footer wt-button')].find(button => button.textContent.trim() === '直接离开'));
  await Promise.all([leave.asElement().click(), editorClosed]);
  assert.equal(editorTab.isClosed(), true, 'Confirming Close must really close the script-opened editor tab');
  assert.equal(closeEvents, 1);
  assert.equal(page.isClosed(), false, 'Closing the editor must leave its parent file-list tab open');
  assert.equal(new URL(page.url()).pathname, '/files-center');
  assert.equal(await page.evaluate(() => window.__navigationContent === document.querySelector('.files-center-container')), true, 'Closing the editor must not reload or replace the parent file list');
  await sameDocument(); await sidebarWidth(72); await active('/files-center');
  assert.equal(await page.evaluate(key => localStorage.getItem(key), preferenceKey), 'true', 'Opening, cancelling and closing a child editor must not change the navigation preference');
  assert.equal(await page.$eval(expand, element => element.getAttribute('aria-expanded')), 'false', 'The parent must retain its collapsed navigation');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.files-center-container'); await sidebarWidth(72);
  assert.equal(await page.$eval(expand, element => element.getAttribute('aria-expanded')), 'false', 'Reload must restore the collapsed desktop preference');
  await active('/files-center');
  await page.click(expand); await sidebarWidth(200);
  await page.waitForFunction(key => localStorage.getItem(key) === 'false', {}, preferenceKey);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.files-center-container'); await sidebarWidth(200);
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
  console.log(`App navigation passed: Data Bank and Assistant links, removed route fallback, navigation preferences, full-width editor, real editor Cancel/Close, responsive assistant layout, and zero model or write requests. Screenshots: ${directory}`);
} catch (error) {
  if (page) await page.screenshot({ path: directory + 'failure.png', fullPage: true, waitForFonts: false }).catch(() => {});
  writeFileSync(directory + 'diagnostics.json', JSON.stringify({ errors, writes, unexpected, requests, requestFailures, assistantWidths, headerGeometries, editorChromeGeometries }, null, 2));
  throw error;
} finally {
  try { if (browser) await browser.close(); }
  finally { await vite.close(); }
}
