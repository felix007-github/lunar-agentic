import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import puppeteer from 'puppeteer';
import { createServer } from 'vite';
import { freeFixturePort, startLunarApiFixture } from './fixtures/lunar-api-fixture.mjs';

const apiPort = await freeFixturePort();
const webPort = await freeFixturePort();
const origin = `http://127.0.0.1:${webPort}`;
const leaseRequests = [];
const vite = await createServer({
  root: fileURLToPath(new URL('../..', import.meta.url)),
  cacheDir: fileURLToPath(new URL('../../node_modules/.vite-e2e/risk-dashboard', import.meta.url)),
  logLevel: 'error',
  define: { 'import.meta.env.VITE_API_URL': JSON.stringify('/api') },
  server: {
    host: '127.0.0.1', port: webPort, watch: null,
    proxy: {
      '/api': {
        target: `http://127.0.0.1:${apiPort}`, changeOrigin: true,
        configure(proxy) {
          proxy.on('proxyReq', (_proxyRequest, request) => {
            if (request.url.includes('/edit-lease')) leaseRequests.push(request.url);
          });
        },
      },
    },
  },
});

const expiryQuote = '合同有效期自2019年4月1日起至2020年3月31日止。';
const reviewQuote = '验收通过后，甲方凭乙方提交的结算文件付款。';
const revisedReviewQuote = '验收通过后，甲方凭乙方提交的结算文件和发票付款。';
const row = '.risk-dashboard__list li';
const drawer = '[role="dialog"].ant-drawer-content';
const highlight = '.ProseMirror[contenteditable="false"] [data-search-citation-highlight]';
const reviewStat = '.risk-dashboard__stat--review';
const stats = '.risk-dashboard__stat strong';
const sideRail = 'aside[aria-label="合同日程和处理概况"]';
const deadlineRow = `${sideRail} section[aria-labelledby="risk-side-deadlines"] li button`;
const recentRow = `${sideRail} section[aria-labelledby="risk-side-history"] li button`;
const assigneeSelect = `${drawer} select[aria-label="负责人"]`;
const reminder = '.risk-dashboard__reminder';

let backend, browser;
try {
  await vite.listen();
  backend = await startLunarApiFixture({ origin, port: apiPort });
  const material = new FormData();
  const html = `<!doctype html><html><body><h1>设备维护合同</h1><p>${expiryQuote}</p>` +
    `<p>交付范围由双方确认。${reviewQuote}双方应留存书面沟通。</p></body></html>`;
  material.set('document_type', 'contract');
  material.append('files', new Blob([html], { type: 'text/html' }), '设备维护合同.html');
  const uploaded = await backend.fetch('/api/library/files', { method: 'POST', body: material });
  assert.equal(uploaded.status, 201, await uploaded.clone().text());
  const [item] = (await uploaded.json()).items;
  const itemPath = `/api/library/items/${item.id}`;
  const json = (method, value) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) });

  async function contractSnapshot() {
    const response = await backend.fetch(itemPath);
    assert.equal(response.status, 200, await response.clone().text());
    const { item: current, content } = await response.json();
    return { content, version: current.htmlVersion, lastModified: current.lastModifiedAt };
  }

  async function waitForCounts(tab, reviewCount, overdueCount = 1, dueSoonCount = 0) {
    await tab.waitForFunction((selector, expected) => {
      const counts = Array.from(document.querySelectorAll(selector), element => element.textContent);
      return counts.join(',') === expected;
    }, {}, stats, [overdueCount, dueSoonCount, reviewCount].join(','));
  }

  async function openReview(tab, expectedQuote = reviewQuote) {
    if (await tab.$eval(reviewStat, element => element.getAttribute('aria-pressed')) === 'false') {
      await tab.locator(reviewStat).click();
    }
    await tab.waitForFunction(selector => document.querySelectorAll(selector).length === 1, {}, row);
    assert.match(await tab.$eval(row, element => element.textContent), /验收付款待核对/);
    await tab.locator(`${row} button`).click();
    await tab.waitForSelector(`${drawer} blockquote`, { visible: true });
    assert.equal(await tab.$eval(`${drawer} blockquote`, element => element.textContent), expectedQuote);
  }

  browser = await puppeteer.launch({ headless: 'shell', timeout: 120000 });
  const page = await browser.newPage();
  await backend.authenticatePage(page);
  await page.setViewport({ width: 1280, height: 800 });
  await page.goto(origin, { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(selector => document.querySelectorAll(selector).length === 2, {}, row);
  assert.equal(await page.$eval('h1', element => element.textContent), 'Dashboard');
  assert.equal(await page.title(), 'Dashboard - Lunar Agent');
  assert.equal(new URL(page.url()).pathname, '/');
  await waitForCounts(page, 1);
  assert.match(await page.$eval('.risk-dashboard__coverage', element => element.textContent), /已扫描 1 份合同/);

  async function openSourceLink(tab, sourceUrl) {
    const [target] = await Promise.all([
      browser.waitForTarget(candidate => candidate.url() === sourceUrl.href),
      tab.locator(`${drawer} .risk-detail__evidence a`).click(),
    ]).catch(error => { throw Error(`No evidence tab opened: ${browser.targets().map(target => target.url()).join(', ')}`, { cause: error }); });
    return target.page();
  }

  async function verifySourceLink(tab, expectedQuote, expectedVersion) {
    const rawHref = await tab.$eval(`${drawer} .risk-detail__evidence a`, element => element.getAttribute('href'));
    const sourceUrl = new URL(rawHref, origin);
    assert.equal(sourceUrl.pathname, `/human-loop/${item.id}`);
    const sourceReference = new URLSearchParams(sourceUrl.hash.slice(1));
    assert.ok(sourceReference.get('riskEvidence'));
    assert.ok(sourceReference.get('version'));
    if (expectedVersion) assert.equal(sourceReference.get('version'), expectedVersion);
    const documentPage = await openSourceLink(tab, sourceUrl);
    try {
      await documentPage.waitForSelector(highlight, { visible: true });
      assert.equal(new URL(documentPage.url()).href, sourceUrl.href);
      assert.equal(await documentPage.$$eval(highlight, elements => elements.map(element => element.textContent).join('')),
        expectedQuote, 'The original sentence alone must be highlighted in the read-only editor');
    } finally { await documentPage.close(); }
    await tab.bringToFront();
    return sourceUrl;
  }

  async function dismissDrawer(tab) {
    await tab.keyboard.press('Escape');
    await tab.waitForSelector(drawer, { hidden: true });
  }

  async function verifyEvidence(stat, expectedTitle, expectedQuote) {
    await page.locator(`.risk-dashboard__stat--${stat}`).click();
    await page.waitForFunction(selector => document.querySelectorAll(selector).length === 1, {}, row);
    assert.match(await page.$eval(row, element => element.textContent), expectedTitle);
    await page.locator(`${row} button`).click();
    await page.waitForSelector(`${drawer} blockquote`, { visible: true });
    assert.equal(await page.$eval(`${drawer} blockquote`, element => element.textContent), expectedQuote);
    const sourceUrl = await verifySourceLink(page, expectedQuote);
    await dismissDrawer(page);
    return sourceUrl;
  }

  const previousEvidence = await verifyEvidence('overdue', /合同到期/, expiryQuote);
  await verifyEvidence('review', /验收付款待核对/, reviewQuote);

  assert.equal(await page.$eval(reviewStat, element => element.getAttribute('aria-pressed')), 'true');
  assert.match(await page.$eval(deadlineRow, element => element.textContent), /设备维护合同.*已到期/);
  assert.equal(await page.$eval(`${deadlineRow} time`, element => element.dateTime), '2020-03-31');
  await page.locator(deadlineRow).click();
  await page.waitForSelector(`${drawer} blockquote`, { visible: true });
  assert.equal(await page.$eval(`${drawer} blockquote`, element => element.textContent), expiryQuote);
  assert.equal((await verifySourceLink(page, expiryQuote)).href, previousEvidence.href);
  await dismissDrawer(page);
  assert.equal(await page.$eval(reviewStat, element => element.getAttribute('aria-pressed')), 'true');
  assert.deepEqual(leaseRequests, [], 'Risk evidence must open the original in read-only mode');

  const readerContext = await browser.createBrowserContext();
  const readerPage = await readerContext.newPage();
  await readerPage.setViewport({ width: 1280, height: 800 });
  await readerPage.goto(origin, { waitUntil: 'domcontentloaded' });
  const member = await readerPage.evaluate(async () => {
    const response = await fetch('/api/auth/register', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: 'dashboardreader', password: 'Dashboard reader fixture 123!' }),
    });
    if (!response.ok) throw Error(`Reader registration failed: ${response.status}`);
    return (await response.json()).user;
  });
  assert.equal(member.documentPermission, 'read');
  await readerPage.goto(origin, { waitUntil: 'domcontentloaded' });
  await waitForCounts(readerPage, 1);
  await readerPage.locator(deadlineRow).click();
  await readerPage.waitForSelector(`${drawer} blockquote`, { visible: true });
  assert.equal(await readerPage.$eval(`${drawer} blockquote`, element => element.textContent), expiryQuote);
  assert.equal(await readerPage.$(assigneeSelect), null, 'Read-only users cannot assign expiry tasks');
  assert.equal(await readerPage.$(`${drawer} .risk-detail__actions`), null, 'Read-only users cannot resolve expiry tasks');
  await dismissDrawer(readerPage);
  await openReview(readerPage);
  assert.equal(await readerPage.$(`${drawer} .risk-detail__actions`), null, 'Read-only account can see evidence without disposition controls');
  await page.bringToFront();

  async function resolveReview(action, status, expectedQuote = reviewQuote) {
    const before = await contractSnapshot();
    await openReview(page, expectedQuote);
    const sourceUrl = new URL(await page.$eval(`${drawer} a`, element => element.href));
    const sourceReference = new URLSearchParams(sourceUrl.hash.slice(1));
    assert.equal(sourceReference.get('version'), before.version);
    const evidenceId = sourceReference.get('riskEvidence');
    assert.ok(evidenceId);
    const path = `/api/risks/items/${item.id}/evidence/${evidenceId}/resolve`;
    const [response] = await Promise.all([
      page.waitForResponse(result => result.request().method() === 'POST' && new URL(result.url()).pathname === path),
      page.locator(`${drawer} ::-p-text(${action})`).click(),
    ]);
    assert.equal(response.status(), 204);
    assert.deepEqual(JSON.parse(response.request().postData()), { version: before.version, status });
    await waitForCounts(page, 0);
    await page.waitForSelector(drawer, { hidden: true });
    assert.equal(await page.$(row), null, 'Handled review is removed from the filtered list');
    const statusLabel = status === 'reviewed' ? '已核对' : '误报';
    await page.waitForFunction((selector, actorName, label) => {
      const entry = document.querySelector(selector);
      const timestamp = entry?.querySelector('time[datetime]')?.dateTime;
      return entry?.textContent.includes('设备维护合同')
        && entry.textContent.includes(actorName)
        && entry.textContent.includes(label)
        && Number.isFinite(Date.parse(timestamp));
    }, {}, recentRow, backend.user.displayName, statusLabel);
    await page.locator(recentRow).click();
    await page.waitForSelector(`${drawer} blockquote`, { visible: true });
    assert.equal(await page.$eval(`${drawer} blockquote`, element => element.textContent), expectedQuote);
    assert.equal(await page.$eval('.risk-dashboard__views button[aria-pressed="true"]', element => element.textContent), '待办');
    await dismissDrawer(page);

    await page.reload({ waitUntil: 'domcontentloaded' });
    await waitForCounts(page, 0);
    assert.match(await page.$eval(row, element => element.textContent), /合同到期/);
    assert.deepEqual(await contractSnapshot(), before, 'Resolving a review preserves saved HTML and version');
    return before.version;
  }

  async function openProcessed(tab, expectedCount, reviewCount = 0, overdueCount = 1) {
    const [response] = await Promise.all([
      tab.waitForResponse(result => result.request().method() === 'GET' && new URL(result.url()).pathname === '/api/risks/processed'),
      tab.locator('.risk-dashboard__views ::-p-text(已处理)').click(),
    ]);
    assert.equal(response.status(), 200);
    const { items: records } = await response.json();
    assert.equal(records.length, expectedCount);
    await tab.waitForFunction((selector, count) => {
      const rows = [...document.querySelectorAll(selector)];
      return rows.length === count && rows.every(element => element.querySelector('time[datetime]'));
    }, {}, row, expectedCount);
    await waitForCounts(tab, reviewCount, overdueCount);
    return records;
  }

  async function verifyProcessed(
    tab, records, status, label, version, quote, { historical = false, canUndo = false, overdueCount = 1 } = {},
  ) {
    const record = records.find(item => item.status === status);
    assert.ok(record, `Missing processed entry for ${status}`);
    assert.equal(record.version, version);
    assert.equal(record.actorName, backend.user.displayName);
    assert.ok(Number.isFinite(Date.parse(record.processedAt)), 'Processing timestamp must be a valid instant');

    const historyRow = `${row}:has(.risk-status--${status})`;
    const details = await tab.$eval(historyRow, element => {
      const time = element.querySelector('time[datetime]');
      return { content: element.textContent, timestamp: time?.dateTime, timeText: time?.textContent };
    });
    assert.ok(details.content.includes(label));
    assert.ok(details.content.includes(backend.user.displayName));
    assert.equal(Date.parse(details.timestamp), Date.parse(record.processedAt));
    assert.ok(details.timeText?.trim());

    await tab.locator(`${historyRow} button`).click();
    await tab.waitForSelector(`${drawer} blockquote`, { visible: true });
    assert.equal(await tab.$eval(`${drawer} blockquote`, element => element.textContent), quote);
    const hasUndo = await tab.$$eval(`${drawer} button`, buttons =>
      buttons.some(button => button.textContent.trim() === '撤销处理'));
    assert.equal(hasUndo, canUndo, 'Only an editor viewing the current processed version can undo it');
    const metadata = await tab.$eval(`${drawer} .risk-detail__metadata`, element => element.textContent);
    assert.match(metadata, /处理人/);
    assert.match(metadata, /处理时间/);
    assert.ok(await tab.$$eval(`${drawer} .risk-detail__metadata time`, (times, processedAt) =>
      times.some(time => Date.parse(time.dateTime) === Date.parse(processedAt)), record.processedAt));
    if (record.kind === 'contract_expiry') {
      assert.equal(record.assigneeName, backend.user.displayName);
      assert.equal(record.dueDate, '2020-03-31');
      assert.match(metadata, /负责人/);
      assert.equal(record.canUndo, false);
    }
    if (historical) {
      assert.equal(await tab.$(`${drawer} .risk-detail__evidence a`), null, 'Old evidence must not open a newer contract');
      assert.match(await tab.$eval(drawer, element => element.textContent), /当前无法定位到该版本原文。/);
    } else {
      await verifySourceLink(tab, quote, version);
    }
    await dismissDrawer(tab);
    await waitForCounts(tab, 0, overdueCount);
  }

  async function assignExpiry(source, assignee) {
    const evidence = new URLSearchParams(source.hash.slice(1));
    const itemId = source.pathname.split('/').at(-1);
    const path = `/api/risks/items/${itemId}/evidence/${evidence.get('riskEvidence')}/assign`;
    await page.waitForSelector(`${assigneeSelect} option[value="${assignee.id}"]`);
    await page.select(assigneeSelect, assignee.id);
    const [response] = await Promise.all([
      page.waitForResponse(result => result.request().method() === 'POST' && new URL(result.url()).pathname === path),
      page.locator(`${drawer} ::-p-text(保存负责人)`).click(),
    ]);
    assert.equal(response.status(), 204);
    assert.deepEqual(JSON.parse(response.request().postData()), {
      version: evidence.get('version'), assigneeId: assignee.id, expectedAssigneeId: null,
    });
    await page.waitForFunction((selector, name) => Array.from(document.querySelectorAll(selector))
      .some(element => element.textContent.includes(name)), {}, row, assignee.displayName);
    await dismissDrawer(page);
  }

  async function resolveExpiry(tab, action, status, assigneeId, version) {
    const [response] = await Promise.all([
      tab.waitForResponse(result => result.request().method() === 'POST' && new URL(result.url()).pathname.endsWith('/resolve')),
      tab.locator(`${drawer} ::-p-text(${action})`).click(),
    ]);
    assert.equal(response.status(), 204);
    assert.deepEqual(JSON.parse(response.request().postData()), { version, status, expectedAssigneeId: assigneeId });
    await tab.waitForSelector(drawer, { hidden: true });
    await tab.waitForSelector(reminder, { hidden: true });
  }

  async function undoReview(record) {
    const before = await contractSnapshot();
    assert.equal(before.version, record.version);
    await page.locator(`${row}:has(.risk-status--reviewed) button`).click();
    await page.waitForSelector(`${drawer} blockquote`, { visible: true });
    const evidence = new URL(await page.$eval(`${drawer} .risk-detail__evidence a`, element => element.href));
    const evidenceId = new URLSearchParams(evidence.hash.slice(1)).get('riskEvidence');
    assert.ok(evidenceId);
    const path = `/api/risks/items/${item.id}/evidence/${evidenceId}/undo`;
    const [response] = await Promise.all([
      page.waitForResponse(result => result.request().method() === 'POST' && new URL(result.url()).pathname === path),
      page.locator(`${drawer} ::-p-text(撤销处理)`).click(),
    ]);
    assert.equal(response.status(), 204);
    assert.deepEqual(JSON.parse(response.request().postData()), { version: record.version, processedAt: record.processedAt });
    await page.waitForSelector(drawer, { hidden: true });
    await waitForCounts(page, 1);
    await page.waitForSelector('::-p-text(暂无处理记录。)', { visible: true });
    assert.equal(await page.$(row), null, 'The undone record leaves processed history');

    await page.locator('.risk-dashboard__views ::-p-text(待办)').click();
    const reviewRow = `${row}:has(.risk-status--review)`;
    await page.waitForSelector(reviewRow, { visible: true });
    assert.match(await page.$eval(reviewRow, element => element.textContent), /验收付款待核对/);

    await page.reload({ waitUntil: 'domcontentloaded' });
    await waitForCounts(page, 1);
    await page.waitForSelector(reviewRow, { visible: true });
    assert.deepEqual(await contractSnapshot(), before, 'Undoing a review preserves saved HTML and version');
    await openProcessed(page, 0, 1);
    await page.locator('.risk-dashboard__views ::-p-text(待办)').click();
  }

  const reviewedVersion = await resolveReview('标记已核对', 'reviewed');
  await readerPage.bringToFront();
  await readerPage.reload({ waitUntil: 'domcontentloaded' });
  await waitForCounts(readerPage, 0);
  const sharedRecords = await openProcessed(readerPage, 1);
  await verifyProcessed(readerPage, sharedRecords, 'reviewed', '已核对', reviewedVersion, reviewQuote);
  await page.bringToFront();

  const [reviewedRecord] = await openProcessed(page, 1);
  await undoReview(reviewedRecord);
  assert.equal(await resolveReview('标记已核对', 'reviewed'), reviewedVersion);

  const beforeRenewal = await contractSnapshot();
  await page.locator(deadlineRow).click();
  await assignExpiry(previousEvidence, backend.user);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.waitForSelector(reminder, { visible: true });
  assert.match(await page.$eval(reminder, element => element.textContent), /1 份合同已到期/);
  await page.locator(deadlineRow).click();
  await resolveExpiry(page, '标记续签', 'renewed', backend.user.id, reviewedVersion);
  await waitForCounts(page, 0, 0);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitForCounts(page, 0, 0);
  assert.equal(await page.$(row), null, 'The renewed expiry leaves pending tasks after reload');
  assert.equal(await page.$(deadlineRow), null, 'The renewed expiry leaves the schedule');
  const afterRenewal = await openProcessed(page, 2, 0, 0);
  await verifyProcessed(page, afterRenewal, 'renewed', '已续签', reviewedVersion, expiryQuote, { overdueCount: 0 });
  assert.deepEqual(await contractSnapshot(), beforeRenewal, 'Assignment and renewal preserve saved HTML and version');
  await page.locator('.risk-dashboard__views ::-p-text(待办)').click();

  const dashboardScroller = '.risk-dashboard__scroll';
  await page.setViewport({ width: 390, height: 800 });
  await page.waitForFunction(() => document.querySelector('.risk-dashboard').clientWidth <= innerWidth);
  assert.equal(await page.$eval('.risk-dashboard', element => element.scrollWidth <= element.clientWidth), true);
  assert.equal(await page.$eval(dashboardScroller, element => element.scrollWidth <= element.clientWidth), true);
  assert.equal(await page.$eval(sideRail, element => (
    element.clientWidth > 0 && element.scrollWidth <= element.clientWidth
  )), true, 'The activity panels fit within the narrow Dashboard');

  await page.setViewport({ width: 390, height: 520 });
  const historyCard = `${sideRail} section[aria-labelledby="risk-side-history"]`;
  await page.$eval(dashboardScroller, element => { element.scrollTop = 0; });
  const scrollPosition = () => page.$eval(dashboardScroller, (element, cardSelector) => {
    const viewport = element.getBoundingClientRect();
    const card = element.querySelector(cardSelector).getBoundingClientRect();
    return {
      dashboardTop: element.scrollTop,
      pageTop: document.scrollingElement.scrollTop,
      navigationTop: document.querySelector('.app-sidebar-header').getBoundingClientRect().top,
      headingTop: document.querySelector('.risk-dashboard__header h1').getBoundingClientRect().top,
      refreshTop: document.querySelector('.risk-dashboard__refresh').getBoundingClientRect().top,
      historyVisible: card.top >= viewport.top - 1 && card.bottom <= viewport.bottom + 1,
    };
  }, historyCard);
  const beforeScroll = await scrollPosition();
  await page.hover(dashboardScroller);
  await page.mouse.wheel({ deltaY: 1000 });
  await page.waitForFunction(selector => document.querySelector(selector).scrollTop > 0,
    { timeout: 5000 }, dashboardScroller);
  const afterScroll = await scrollPosition();
  assert.ok(afterScroll.dashboardTop > beforeScroll.dashboardTop, 'Wheel scrolling moves the Dashboard content');
  assert.equal(afterScroll.pageTop, beforeScroll.pageTop, 'The document viewport stays in place');
  assert.equal(afterScroll.navigationTop, beforeScroll.navigationTop, 'Platform navigation stays in place');
  assert.equal(afterScroll.headingTop, beforeScroll.headingTop, 'The Dashboard heading stays in place');
  assert.equal(afterScroll.refreshTop, beforeScroll.refreshTop, 'The refresh button stays in place');
  assert.equal(afterScroll.historyVisible, true, 'The last activity panel is reachable by scrolling');
  await page.$eval(dashboardScroller, element => { element.scrollTop = 0; });
  await page.setViewport({ width: 390, height: 800 });

  const leaseId = randomUUID().replaceAll('-', '');
  const acquired = await backend.fetch(`${itemPath}/edit-lease`, json('POST', { lease_id: leaseId }));
  assert.equal(acquired.status, 200);
  const lease = await acquired.json();
  assert.equal(lease.acquired, true);
  try {
    const changed = await backend.fetch(`${itemPath}/html`, json('PUT', {
      html: html.replace('2020年3月31日', '2020年6月30日').replace(reviewQuote, revisedReviewQuote),
      expected_version: lease.version, lease_id: leaseId,
    }));
    assert.equal(changed.status, 200, await changed.clone().text());
  } finally {
    await backend.fetch(`${itemPath}/edit-lease/release`, json('POST', { lease_id: leaseId }));
  }

  await page.setViewport({ width: 1280, height: 800 });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitForCounts(page, 1);
  const falsePositiveVersion = await resolveReview('标记误报', 'false_positive', revisedReviewQuote);
  const records = await openProcessed(page, 3);
  await verifyProcessed(page, records, 'false_positive', '误报', falsePositiveVersion, revisedReviewQuote, { canUndo: true });
  await verifyProcessed(page, records, 'reviewed', '已核对', reviewedVersion, reviewQuote, { historical: true });
  await verifyProcessed(page, records, 'renewed', '已续签', reviewedVersion, expiryQuote, { historical: true });
  await page.locator('.risk-dashboard__views ::-p-text(待办)').click();
  await page.waitForFunction(selector => {
    const pendingRows = [...document.querySelectorAll(selector)];
    return pendingRows.length === 1 && pendingRows[0].textContent.includes('合同到期');
  }, {}, row);
  await waitForCounts(page, 0);
  assert.equal(await page.$(reminder), null, 'A new version does not inherit the previous expiry assignment');
  assert.deepEqual(leaseRequests, [], 'History and original evidence viewing do not acquire document editing leases');

  await page.goto(previousEvidence.href, { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.querySelector('[role="alert"]')?.textContent.includes('资料版本已变化'));
  await page.waitForSelector('.ProseMirror[contenteditable="false"]');
  assert.equal(await page.$(highlight), null, 'Stale risk evidence must not highlight the changed document');

  const printPage = await browser.newPage();
  const upcomingDate = new Date(Date.now() + 3 * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
  const pdfQuote = `This contract expires on ${upcomingDate}.`;
  const pdfFiles = new FormData();
  pdfFiles.set('document_type', 'contract');
  try {
    await printPage.setContent(`<h1>Equipment Service Agreement</h1><p style="break-before:page">${pdfQuote}</p>`);
    pdfFiles.append('files', new Blob([await printPage.pdf()], { type: 'application/pdf' }), 'equipment-pdf-only.pdf');
    await printPage.setContent('<svg width="100" height="100"><rect width="100" height="100" /></svg>');
    pdfFiles.append('files', new Blob([await printPage.pdf()], { type: 'application/pdf' }), 'no-text-layer.pdf');
  } finally {
    await printPage.close();
  }
  const pdfUpload = await backend.fetch('/api/library/files', { method: 'POST', body: pdfFiles });
  assert.equal(pdfUpload.status, 201, await pdfUpload.clone().text());
  const pdf = (await pdfUpload.json()).items.find(item => item.filename === 'equipment-pdf-only.pdf');
  assert.ok(pdf, 'The text PDF is accepted on its own');
  const pdfDetail = await backend.fetch(`/api/library/items/${pdf.id}`);
  assert.equal(pdfDetail.status, 200);
  const { item: currentPdf } = await pdfDetail.json();
  assert.ok(currentPdf.pdfVersion);
  const grant = await backend.fetch(`/api/auth/users/${member.id}`, json('PATCH', { documentPermission: 'edit' }));
  assert.equal(grant.status, 200);
  await page.goto(origin, { waitUntil: 'domcontentloaded' });
  await waitForCounts(page, 0, 1, 1);
  const pdfRisk = `${row}:has(.risk-status--due_soon) button`;
  assert.match(await page.$eval(pdfRisk, element => element.textContent), /equipment-pdf-only/);
  await page.locator(pdfRisk).click();
  await page.waitForSelector(`${drawer} blockquote`, { visible: true });
  assert.equal(await page.$eval(`${drawer} blockquote`, element => element.textContent), pdfQuote);
  assert.match(await page.$eval('.risk-dashboard__coverage', element => element.textContent), /已扫描 2 份合同.*1 份暂无法扫描/);
  const pdfEvidence = new URL(await page.$eval(`${drawer} .risk-detail__evidence a`, element => element.href));
  assert.equal(pdfEvidence.pathname, `/human-loop/${pdf.id}`);
  const pdfReference = new URLSearchParams(pdfEvidence.hash.slice(1));
  assert.equal(pdfReference.get('version'), currentPdf.pdfVersion);

  await assignExpiry(pdfEvidence, member);
  assert.equal(await page.$(reminder), null, 'The assigning admin does not see another user’s reminder');
  await readerPage.bringToFront();
  const [reminderResponse] = await Promise.all([
    readerPage.waitForResponse(result => new URL(result.url()).pathname === '/api/risks/reminders'),
    readerPage.goto(`${origin}/files-center`, { waitUntil: 'domcontentloaded' }),
  ]);
  assert.equal(reminderResponse.status(), 200);
  assert.equal((await reminderResponse.json()).count, 1);
  await readerPage.waitForSelector('.app-navigation-reminders', { visible: true });
  assert.equal(await readerPage.$eval('.app-navigation-reminders', badge => badge.textContent), '1');
  await readerPage.locator('.app-navigation a[href="/"]').click();
  await waitForCounts(readerPage, 0, 1, 1);
  assert.match(await readerPage.$eval(reminder, element => element.textContent), /1 份合同将在 7 天内到期/);
  await readerPage.locator(reminder).click();
  await readerPage.waitForFunction(selector => document.querySelectorAll(selector).length === 1, {}, row);
  assert.match(await readerPage.$eval(row, element => element.textContent), /equipment-pdf-only/);
  await readerPage.locator(`${row} button`).click();
  await resolveExpiry(readerPage, '标记终止', 'terminated', member.id, currentPdf.pdfVersion);
  await waitForCounts(readerPage, 0);
  await readerContext.close();
  await page.bringToFront();
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitForCounts(page, 0);
  const afterTermination = await openProcessed(page, 4);
  const termination = afterTermination.find(record => record.status === 'terminated');
  assert.ok(termination, 'The member’s termination is visible in shared history');
  assert.equal(termination.itemId, pdf.id);
  assert.equal(termination.version, currentPdf.pdfVersion);
  assert.equal(termination.assigneeName, member.displayName);
  assert.equal(termination.actorName, member.displayName);
  assert.equal(termination.dueDate, upcomingDate);
  const terminatedRow = `${row}:has(.risk-status--terminated)`;
  assert.match(await page.$eval(terminatedRow, element => element.textContent), /已终止/);
  await page.locator(`${terminatedRow} button`).click();
  await page.waitForSelector(`${drawer} blockquote`, { visible: true });
  assert.equal(await page.$eval(`${drawer} blockquote`, element => element.textContent), pdfQuote);
  assert.equal(await page.$eval(`${drawer} .risk-detail__evidence a`, element => element.href), pdfEvidence.href);

  const pdfPage = await openSourceLink(page, pdfEvidence);
  const pdfFrame = '.library-material-review__pdf-frame';
  await pdfPage.waitForSelector(pdfFrame, { visible: true });
  assert.equal(await pdfPage.$eval('.library-material-review__pdf-evidence blockquote', element => element.textContent), pdfQuote);
  assert.equal(await pdfPage.$eval(pdfFrame, element => element.title), 'PDF 原文，第 2 页');
  assert.equal(await pdfPage.$eval(pdfFrame, element => element.src), `${origin}/api/library/items/${pdf.id}/download?inline=true#page=2`);
  assert.deepEqual(leaseRequests, [], 'PDF viewing never acquires an edit lease');

  pdfReference.set('version', `pdf:${'0'.repeat(64)}`);
  pdfEvidence.hash = pdfReference.toString();
  await pdfPage.goto(pdfEvidence.href, { waitUntil: 'domcontentloaded' });
  await pdfPage.waitForFunction(() => document.querySelector('[role="alert"]')?.textContent.includes('资料版本已变化'));
  assert.equal(await pdfPage.$(pdfFrame), null, 'Stale PDF evidence must not navigate to a page');
  console.log('PASS: expiry assignments, personal reminders, renewal and termination, risk evidence, processed history, review dispositions, undo persistence, permission controls, and version checks.');
} finally {
  await browser?.close();
  await vite.close();
  await backend?.cleanup();
}
