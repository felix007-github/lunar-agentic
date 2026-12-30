import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { EventEmitter, once } from 'node:events';
import { mkdir, mkdtemp, readFile, realpath, rm } from 'node:fs/promises';
import { dirname, isAbsolute, join } from 'node:path';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer';
import { createServer } from 'vite';
import { freeFixturePort, startLunarApiFixture } from './fixtures/lunar-api-fixture.mjs';

// Optional local PDF input for manual verification. The default suite is entirely synthetic.
const { values: { pdf } } = parseArgs({ options: { pdf: { type: 'string' } } });
if (pdf && (!isAbsolute(pdf) || /^[\\/]{2}/.test(pdf))) throw Error('Expected an absolute local PDF path');
const content = pdf ? await readFile(pdf)
  : Buffer.from('<html><body><p>合同有效期自2019年4月1日起至2020年3月31日止。</p></body></html>');
if (pdf) assert.equal(content.subarray(0, 5).toString(), '%PDF-');
const apiPort = await freeFixturePort();
const webPort = await freeFixturePort();
const origin = 'http://127.0.0.1:' + webPort;
const stream = '/api/risks/reminders/stream';
const ableConnections = new Set();
const network = new EventEmitter();
let interrupted = false, peakConnections = 0;
const vite = await createServer({
  root: fileURLToPath(new URL('../..', import.meta.url)),
  cacheDir: fileURLToPath(new URL('../../node_modules/.vite-e2e/risk-devices', import.meta.url)),
  logLevel: 'error',
  define: { 'import.meta.env.VITE_API_URL': JSON.stringify('/api') },
  server: {
    host: '127.0.0.1', port: webPort, strictPort: true, watch: null, hmr: false, ws: false,
    proxy: { '/api': { target: 'http://127.0.0.1:' + apiPort, changeOrigin: true } },
  },
  plugins: [{
    name: 'risk-test-network',
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        if (req.url !== stream || req.headers['x-fixture-device'] !== 'able') return next();
        if (interrupted) {
          res.writeHead(503).end();
          network.emit('retry');
          return;
        }
        ableConnections.add(res);
        peakConnections = Math.max(peakConnections, ableConnections.size);
        res.once('close', () => ableConnections.delete(res));
        network.emit('stream-open', performance.now());
        next();
      });
    },
  }],
});

const row = '.risk-dashboard__list li:has(.risk-status--overdue)';
const assignee = 'select[aria-label="负责人"]';
const reminder = '.risk-dashboard__reminder';
const badge = '.app-navigation-reminders';
const responsePath = response => new URL(response.url()).pathname;
const root = fileURLToPath(new URL('../../.cache/lunar-api/', import.meta.url));
await mkdir(root, { recursive: true });
const cache = await realpath(root);
const dataDir = await mkdtemp(join(cache, 'risk-devices-'));
const browsers = [];
let backend;

async function createUser(username, displayName, role) {
  const password = randomUUID();
  const post = await backend.fetch('/api/auth/users', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, displayName, role, password }),
  });
  assert.equal(post.status, 201);
  const { user } = await post.json();
  if (role === 'member') {
    const grant = await backend.fetch('/api/auth/users/' + user.id, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ documentPermission: 'edit' }),
    });
    assert.equal(grant.status, 200);
  }
  return { ...user, password };
}

async function login(user) {
  const browser = await puppeteer.launch({ headless: 'shell', timeout: 120_000 });
  browsers.push(browser);
  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 800 });
  if (user.role === 'member') await page.setExtraHTTPHeaders({ 'x-fixture-device': 'able' });
  await page.goto(origin, { waitUntil: 'domcontentloaded' });
  // Replace both fields, including the development login form's prefilled values.
  for (const [selector, value] of [['#auth-username', user.username], ['#auth-password', user.password]]) {
    await page.locator(selector).click();
    const modifier = process.platform === 'darwin' ? 'Meta' : 'Control';
    await page.keyboard.down(modifier);
    await page.keyboard.press('KeyA');
    await page.keyboard.up(modifier);
    await page.keyboard.type(value);
  }
  const [login] = await Promise.all([
    page.waitForResponse(response => responsePath(response) === '/api/auth/login'),
    page.locator('#auth-submit[aria-disabled="false"]').click(),
  ]);
  const credentials = JSON.parse(login.request().postData());
  assert.ok(credentials.username === user.username && credentials.password === user.password);
  assert.equal(login.status(), 200);
  assert.equal((await login.json()).user.id, user.id);
  await page.waitForSelector(row, { visible: true });
  assert.equal(await page.$eval(row, element => element.textContent.includes('负责人 未指定')), true);
  return page;
}

async function checkViews(dashboard, sidebar, assigned) {
  const options = { polling: 'mutation', timeout: 12_000 };
  await Promise.all([
    dashboard.waitForFunction((selector, banner, expected) => {
      const task = document.querySelector(selector);
      const alert = document.querySelector(banner);
      return task?.textContent.includes(expected ? '负责人 Able' : '负责人 未指定')
        && (expected ? alert?.textContent.includes('1 份合同已到期') : !alert);
    }, options, row, reminder, assigned),
    sidebar.waitForFunction((selector, expected) => {
      const status = document.querySelector(selector);
      return expected ? status?.textContent === '1' && status.title.includes('你负责的') : !status;
    }, options, badge, assigned),
  ]);
}

try {
  await vite.listen();
  backend = await startLunarApiFixture({ mode: 'risk', origin, port: apiPort, dataDir });
  const admin = await createUser('admin', 'Admin', 'admin');
  const able = await createUser('test01', 'Able', 'member');
  const body = new FormData();
  body.set('document_type', 'contract');
  body.append('files', new Blob([content], { type: pdf ? 'application/pdf' : 'text/html' }),
    pdf ? '设备工单运维服务协议.pdf' : '设备工单运维服务协议.html');
  const upload = await backend.fetch('/api/library/files', { method: 'POST', body });
  assert.equal(upload.status, 201);
  const [contract] = (await upload.json()).items;
  const contractUrl = '/api/library/items/' + contract.id;
  async function snapshot() {
    const response = await backend.fetch(contractUrl);
    assert.equal(response.status, 200);
    const { item, content: html } = await response.json();
    if (pdf) {
      const download = await backend.fetch(contractUrl + '/download');
      assert.equal(download.status, 200);
      assert.ok(Buffer.from(await download.arrayBuffer()).equals(content), 'PDF bytes must remain unchanged');
    }
    return { version: pdf ? item.pdfVersion : item.htmlVersion, html, updated: item.lastModifiedAt };
  }
  const before = await snapshot();
  const manager = await login(admin);
  const dashboard = await login(able);
  assert.notEqual(dashboard.browser().process().pid, manager.browser().process().pid);
  const sidebar = await dashboard.browser().newPage();
  await sidebar.setExtraHTTPHeaders({ 'x-fixture-device': 'able' });
  const [firstCount] = await Promise.all([
    sidebar.waitForResponse(response => responsePath(response) === '/api/risks/reminders'),
    sidebar.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' }),
  ]);
  assert.equal((await firstCount.json()).count, 0);
  await checkViews(dashboard, sidebar, false);
  const ableTabs = [dashboard, sidebar];
  const loadedAt = () => Promise.all(ableTabs.map(tab => tab.evaluate(() => performance.timeOrigin)));
  const starts = await loadedAt();
  assert.equal(ableConnections.size, 1);
  await manager.locator(row + ' button').click();

  async function change(assign, offline = false) {
    if (assign) {
      await manager.waitForSelector(assignee + ':enabled option[value="' + able.id + '"]:enabled');
      await manager.select(assignee, able.id);
    } else {
      await manager.locator('.risk-detail__assignment ::-p-text(取消分派)').click();
    }
    const action = assign ? 'assign' : 'unassign';
    const button = assign ? '.risk-detail__assignment ::-p-text(保存负责人)' : '.ant-popconfirm button ::-p-text(确认取消)';
    await manager.evaluate(() => document.addEventListener('click', () => {
      window.actionStarted = Date.now();
    }, { once: true, capture: true }));
    const [response] = await Promise.all([
      manager.waitForResponse(result => result.request().method() === 'POST'
        && responsePath(result).endsWith('/' + action))
        .catch(cause => { throw Error('No response for ' + action, { cause }); }),
      manager.locator(button).click(),
    ]);
    assert.equal(response.status(), 204);
    const saved = Date.now();
    const input = JSON.parse(response.request().postData());
    assert.equal(input.version, before.version);
    assert.equal(assign ? input.assigneeId : input.expectedAssigneeId, able.id);
    if (!offline) {
      await checkViews(dashboard, sidebar, assign);
      const displayed = Date.now();
      const start = await manager.evaluate(() => window.actionStarted);
      console.log(action, 'click to both views (ms)', displayed - start,
        'HTTP 204 to both views (ms)', displayed - saved);
    }
    await manager.waitForFunction((selector, assigned) => document.querySelector(selector)?.value === assigned,
      { polling: 'mutation' }, assignee, assign ? able.id : '');
    await manager.waitForFunction((selector, name) => document.querySelector(selector)?.textContent.includes(name),
      { polling: 'mutation' }, row, assign ? '负责人 Able' : '负责人 未指定');
  }

  await change(true);
  await change(false);
  assert.equal(peakConnections, 1, 'Able dashboard and sidebar must share a single SSE connection');

  // A write committed while the client is offline must be reconciled on reconnect.
  console.log('Testing interruption and missed-assignment recovery');
  interrupted = true;
  const retry = once(network, 'retry', { signal: AbortSignal.timeout(12_000) });
  for (const connection of ableConnections) connection.destroy();
  await Promise.all([retry, change(true, true)]);
  await checkViews(dashboard, sidebar, false);
  interrupted = false;
  await checkViews(dashboard, sidebar, true);
  console.log('Able refreshed after reconnect');
  assert.equal(ableConnections.size, 1);
  await change(false);

  if (!pdf) {
    // Exercise browser offline/online events separately from the 503 fallback above.
    const setOffline = value => Promise.all(ableTabs.map(async tab => {
      await tab.setOfflineMode(value);
      await tab.waitForFunction(expected => navigator.onLine === expected, { polling: 50, timeout: 12_000 }, !value);
    }));
    const [originalStream] = ableConnections;
    await Promise.all([
      once(originalStream, 'close', { signal: AbortSignal.timeout(12_000) }),
      setOffline(true),
    ]);
    assert.equal(ableConnections.size, 0);
    await change(true, true);
    await checkViews(dashboard, sidebar, false);
    assert.equal(ableConnections.size, 0, 'The assignment was committed while Able was offline');

    const restored = performance.now();
    const [[connected], displayed] = await Promise.all([
      once(network, 'stream-open', { signal: AbortSignal.timeout(12_000) }),
      checkViews(dashboard, sidebar, true).then(() => performance.now()),
      setOffline(false),
    ]);
    console.log('Browser reconnect (ms)', Math.round(connected - restored),
      'online to both views (ms)', Math.round(displayed - restored));
    assert.equal(ableConnections.size, 1);
    await change(false);
  }
  assert.deepEqual(await loadedAt(), starts, 'Neither remote view may reload');
  assert.equal(peakConnections, 1);
  assert.ok(!await manager.$(reminder), 'Admin should not receive reminders for Able');
  assert.deepEqual(await snapshot(), before);
  if (pdf) assert.ok((await readFile(pdf)).equals(content), 'External source file must remain unchanged');
  console.log('PASS: isolated Admin/Able browsers, live dashboard and sidebar, reconnect catch-up and unchanged contract.');
} finally {
  await Promise.allSettled(browsers.map(browser => browser.close()));
  await vite.close();
  await backend?.cleanup();
  if (dirname(dataDir) === cache && await realpath(dataDir) === dataDir) {
    await rm(dataDir, { recursive: true, force: true });
  }
}
