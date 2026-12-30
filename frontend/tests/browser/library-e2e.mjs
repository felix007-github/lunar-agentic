import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { setTimeout as delay } from 'node:timers/promises';
import { createServer } from 'vite';
import puppeteer from 'puppeteer';
import { mockedEditLease } from './fixtures/edit-lease.fixture.mjs';

// All accounts, material and writes in this test exist only in this fixture.
const fixturePath = fileURLToPath(import.meta.url);
const sourceDigest = () => createHash('sha256').update(readFileSync(fixturePath)).digest('hex');
const startingSourceDigest = sourceDigest();
const directory = fileURLToPath(new URL('../../.cache/data-bank-e2e/' + randomUUID() + '/', import.meta.url));
mkdirSync(directory, { recursive: true });
const createdAt = '2026-12-10T00:00:00Z';
const lastModifiedAt = '2026-12-10T07:41:26Z';
const htmlVersions = new Map();
const versionFor = id => htmlVersions.get(id) ?? '0'.repeat(32);
const advanceVersion = id => { const next = randomUUID().replaceAll('-', ''); htmlVersions.set(id, next); return next; };
const actorName = 'Library fixture with a deliberately long display name';
const originalActorId = '0123456789abcdef0123456789abcdef';
const memberActorId = 'fedcba9876543210fedcba9876543210';
const adminActorId = '123456789abcdef0123456789abcdef0';
let actorId = originalActorId;
let actorRole = 'member';
let actorPermission = 'edit';
const currentActorName = () => actorId === originalActorId ? actorName : actorId === memberActorId ? 'Shared library member' : 'Shared library administrator';
const publicId = (localId, ownerId = originalActorId) =>
  createHash('sha256').update(`${ownerId}:${localId}`).digest('hex').slice(0, 12);
const material = (localId, source, filename, fileType, extra = {}) => {
  const ownerId = extra.ownerId ?? originalActorId;
  const htmlDocumentId = fileType === 'text/html'
    ? createHash('sha256').update(`${ownerId}:${localId}`).digest('hex').slice(0, 32) : undefined;
  return {
    id: publicId(localId, ownerId), ownerId, source, sourceId: localId.split(':')[1], title: filename, filename, fileType,
    size: 128, createdAt, updatedAt: createdAt, uploaderName: '原始文档', documentType: null,
    canRename: true, canDelete: true, htmlDocumentId, ...extra,
  };
};
const forActor = (item, { detail = false } = {}) => {
  const { ownerId, source, sourceId, htmlDocumentId, ...data } = item;
  const owner = ownerId === actorId;
  const manages = owner || actorRole === 'admin';
  const editableHtml = item.fileType === 'text/html';
  const canEdit = editableHtml && (actorRole === 'admin' || actorPermission === 'edit');
  return { ...data, ...(htmlDocumentId && { htmlVersion: versionFor(htmlDocumentId) }), ...(source === 'reference' && { sourceId }), ...(detail && owner && htmlDocumentId && { htmlDocumentId }),
    canRename: manages && item.canRename !== false, canDelete: manages && item.canDelete,
    canEdit, canOpenPrivateWorkspace: owner && editableHtml };
};
const workspaceAction = item => item.fileType === 'application/pdf' ? '预览' : forActor(item).canEdit ? '编辑文档' : '人工审核';
const pdfPreviewPath = id => '/api/library/items/' + encodeURIComponent(id) + '/download?inline=true';
const pdf = material('file:' + 'e'.repeat(64), 'file', 'standalone.pdf', 'application/pdf');
const html = material('file:fixture-html', 'file', 'standalone.html', 'text/html', {
  intakeSource: null, lastModifiedAt, lastModifiedBy: 'editor-maya',
});
const htmlReviewFixture = (caseId, stem, htmlHash, intakeSource, ownerId = originalActorId) => {
  const html = material('file:' + htmlHash, 'file', stem + '.html', 'text/html', { intakeSource, ownerId });
  const review = material('review:' + caseId, 'file', html.filename, 'text/html', {
    ownerId, sourceId: caseId, title: stem, htmlDocumentId: caseId, size: html.size, intakeSource,
  });
  return { html, review };
};
const originalReviewed = htmlReviewFixture('1'.repeat(32), 'archived', 'b'.repeat(64), 'existing_sync');
const originalPdf = material('file:' + 'a'.repeat(64), 'file', 'archived.pdf', 'application/pdf', { intakeSource: null });
const sameNameUpload = {
  pdf: material('file:' + 'c'.repeat(64), 'file', 'same-name.pdf', 'application/pdf'),
  html: material('file:' + 'd'.repeat(64), 'file', 'same-name.html', 'text/html'),
};
const memberReviewed = htmlReviewFixture('3'.repeat(32), 'member-archive', '8'.repeat(64), 'manual_upload', memberActorId);
const memberPdf = material('file:' + '7'.repeat(64), 'file', 'member-archive.pdf', 'application/pdf', { ownerId: memberActorId });
const memberDuplicatePdf = material('file:' + pdf.sourceId, 'file', pdf.filename, pdf.fileType, {
  ownerId: memberActorId, title: 'Member duplicate PDF', uploaderName: 'Shared library member', documentType: 'law',
});
const memberUploadHash = '6'.repeat(64);
const memberUploadId = publicId('file:' + memberUploadHash, memberActorId);
const standaloneUploadId = publicId('file:fixture-upload');
const standaloneDeleteError = '暂时无法删除该资料，请重试。';
const listingAfterDeleteError = '刷新资料列表暂时失败。';
const reference = material('reference:fixture-reference', 'reference', 'reference.txt', 'text/plain', {
  sourceId: 'NY-2026', synthetic: false, intakeSource: 'search_import',
  sources: [
    { sourceId: 'NY-2026', title: 'New York source snapshot', jurisdiction: 'New York', year: 2026, topic: 'delivery', synthetic: false },
  ],
});
const otherReference = material('reference:fixture-other-reference', 'reference', 'other-reference.txt', 'text/plain', {
  sourceId: 'CA-2025', synthetic: false,
  sources: [
    { sourceId: 'CA-2025', title: 'California source snapshot', jurisdiction: 'California', year: 2025, topic: 'delivery', synthetic: false },
  ],
});
const baseMaterials = [originalReviewed.review, originalPdf, pdf, html, reference, otherReference];
const reportMatch = material('file:' + 'f'.repeat(64), 'file', 'research-report.html', 'text/html', {
  title: 'Appendix report', documentType: 'report', intakeSource: 'manual_upload', uploaderName: actorName,
});
const uncategorizedMatch = material('file:fixture-filter-uncategorized', 'file', 'appendix-draft.html', 'text/html', {
  title: '', intakeSource: null, uploaderName: 'Reviewer Nina',
});
const contractMatch = material('file:fixture-filter-contract', 'file', 'appendix-contract.html', 'text/html', { documentType: 'contract' });
const syncedReportMatch = material('file:fixture-filter-synced-report', 'file', 'appendix-synced-report.html', 'text/html', {
  documentType: 'report', intakeSource: 'existing_sync',
});
const background = material('file:fixture-background', 'file', 'background-local.html', 'text/html', { documentType: 'report' });
const filterFillers = [
  background,
  ...Array.from({ length: 3 }, (_, index) =>
    material('file:fixture-filter-filler-' + index, 'file', 'background-' + index + '.html', 'text/html', { documentType: 'report' })),
];
let materials = [...baseMaterials, ...filterFillers, reportMatch, uncategorizedMatch, contractMatch, syncedReportMatch];
const indexStatuses = new Map([
  [html.id, 'failed'], [pdf.id, 'no-text'], [originalReviewed.review.id, 'building'],
  [originalPdf.id, 'queued'], [otherReference.id, 'disabled'], [background.id, 'unpublished'],
]);
const text = 'Reference source text. <script>This must remain literal text.</script>';
const sourceHtml = '<!doctype html><html><body><h1>Read-only library content</h1><p>Safe <em>formatted</em> material.</p><img src="https://data-bank-trap.invalid/image" onerror="window.__libraryInjected=true"><script>window.__libraryInjected=true</script></body></html>';
const uploadedHtml = '<p>Uploaded independent HTML</p>';
const standaloneDocuments = [
  { id: html.htmlDocumentId, itemId: html.id, fileId: html.sourceId,
    content: '<p>Standalone HTML in Human Loop</p>' },
  { id: sameNameUpload.html.htmlDocumentId, itemId: sameNameUpload.html.id, fileId: sameNameUpload.html.sourceId,
    content: uploadedHtml },
  { id: material('file:' + memberUploadHash, 'file', 'member-upload.html', 'text/html', { ownerId: memberActorId }).htmlDocumentId,
    itemId: memberUploadId, fileId: memberUploadHash,
    content: '<p>Member-owned shared upload</p>' },
];
let legacyHtml = '<p>Legacy review HTML</p>';
const legacyDocumentPath = '/api/html-documents/' + originalReviewed.review.htmlDocumentId;
const legacyHtmlPath = '/api/files/' + originalReviewed.html.sourceId + '/download';
const legacyHistoryPath = '/api/ai-editor/documents/' + originalReviewed.review.htmlDocumentId + '/messages';
const legacyHistory = 'Private history of the archived HTML.';
const memberLegacyHtml = '<p>Member legacy review HTML</p>';
const memberLegacyHistory = 'Private history of the member’s legacy HTML.';
const memberDocumentPath = '/api/html-documents/' + memberReviewed.review.htmlDocumentId;
const memberHtmlPath = '/api/files/' + memberReviewed.html.sourceId + '/download';
const memberHistoryPath = '/api/ai-editor/documents/' + memberReviewed.review.htmlDocumentId + '/messages';
const legacyPrivatePaths = new Map([
  ...[legacyDocumentPath, legacyHtmlPath, legacyHistoryPath].map(path => [path, originalReviewed]),
  ...[memberDocumentPath, memberHtmlPath, memberHistoryPath].map(path => [path, memberReviewed]),
]);
const writes = [], requests = [], errors = [], unexpected = [], consoleErrors = [];
let scopedAssistantNavigation = false;
let releaseUploadFailure;
const uploadFailure = new Promise(resolve => { releaseUploadFailure = resolve; });
let standaloneDeleteAttempts = 0;
let failListingAfterDelete = false;
const renameCalls = [];
let releaseRenameFailure, releaseLateRename;
const renameFailure = new Promise(resolve => { releaseRenameFailure = resolve; });
const lateRename = new Promise(resolve => { releaseLateRename = resolve; });
const server = await createServer({
  root: fileURLToPath(new URL('../..', import.meta.url)),
  cacheDir: fileURLToPath(new URL('../../node_modules/.vite-e2e/data-bank', import.meta.url)),
  server: { host: '127.0.0.1', port: 0, strictPort: false, watch: { ignored: ['**/.cache/**'] } },
  define: Object.fromEntries(Object.entries({
    VITE_API_URL: '/api', VITE_CORE_API_URL: '/api', VITE_AI_EDITOR_ENDPOINT: '/api/ai-editor/chat',
  })
    .map(([key, value]) => ['import.meta.env.' + key, JSON.stringify(value)])),
});
let browser, page;
try {
  await server.listen();
  const origin = new URL(server.resolvedUrls.local[0]).origin;
  browser = await puppeteer.launch({ headless: true, ignoreDefaultArgs: ['--hide-scrollbars'], timeout: 120000 });
  page = await browser.newPage();
  page.setDefaultTimeout(60000);
  page.setDefaultNavigationTimeout(120000);
  await page.setViewport({ width: 1560, height: 1000 });
  await page.evaluateOnNewDocument(() => {
    window.__libraryOpened = [];
    window.open = (...args) => { window.__libraryOpened.push(args); return null; };
    window.__libraryForms = [];
    const send = XMLHttpRequest.prototype.send;
    XMLHttpRequest.prototype.send = function (body) {
      if (body instanceof FormData) window.__libraryForms.push([...body.entries()].map(([key, value]) => ({
        key, value: value instanceof File ? { filename: value.name, type: value.type } : value,
      })));
      return send.call(this, body);
    };
    window.__libraryClickEvents = [];
    document.addEventListener('click', event => window.__libraryClickEvents.push({ target: event.target.tagName, text: event.target.textContent?.trim(), trusted: event.isTrusted, x: event.clientX, y: event.clientY }), true);
  });
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') consoleErrors.push(message.text()); });
  await page.setRequestInterception(true);
  page.on('request', request => { void (async () => {
    const url = new URL(request.url());
    const lease = url.origin === origin && mockedEditLease(request);
    if (lease) {
      const documentId = lease.resource === 'html-documents'
        ? lease.id
        : materials.find(item => item.id === lease.id)?.htmlDocumentId;
      return lease.respond(versionFor(documentId), currentActorName());
    }
    if (url.pathname.startsWith('/api/')) {
      const path = decodeURIComponent(url.pathname), method = request.method();
      requests.push(method + ' ' + path + url.search);
      const json = (value, status = 200) => request.respond({ status, contentType: 'application/json', body: JSON.stringify(value) });
      if (method === 'GET' && path === '/api/risks/reminders') return json({ count: 0 });
      if (method === 'GET' && path === '/api/risks/reminders/stream') return request.respond({ status: 204 });
      if ((method === 'GET' && path === '/api/auth/me') || (method === 'POST' && path === '/api/auth/session/renew')) {
        return json({ user: { id: actorId, username: 'library-test', displayName: currentActorName(), role: actorRole, documentPermission: actorPermission, active: true, createdAt } });
      }
      if (method === 'POST' && path === '/api/library/index-status') {
        const { itemIds } = JSON.parse(request.postData());
        assert.ok(itemIds.length > 0 && itemIds.length <= 100);
        return json({ statuses: Object.fromEntries(itemIds.filter(id => materials.some(item => item.id === id))
          .map(id => [id, indexStatuses.get(id) ?? 'ready'])) });
      }
      if (method !== 'GET') writes.push(method + ' ' + path);
      if (path === '/api/auth/status') return json({ setupRequired: false, registrationEnabled: true });
      if (scopedAssistantNavigation && method === 'GET') {
        if (path === '/api/legal/state') return json({ conversations: [] });
        if (path === '/api/legal/ai-status') return json({ status: 'ready' });
      }
      const standaloneDocument = standaloneDocuments.find(document => [
        '/api/html-documents/' + document.id,
        '/api/html-documents/' + document.id + '/html',
        '/api/files/' + document.fileId + '/download',
        '/api/ai-editor/documents/' + document.id + '/messages',
      ].includes(path));
      if (standaloneDocument) {
        const item = materials.find(value => value.id === standaloneDocument.itemId);
        if (!item || actorId !== item.ownerId) return json({ message: 'Document not found' }, 404);
        if (path.endsWith('/download')) return request.respond({ status: 200, contentType: 'text/html', body: standaloneDocument.content });
        if (path.endsWith('/messages')) return json({ items: [], has_more: false });
        if (method === 'PUT') {
          const payload = JSON.parse(request.postData());
          assert.equal(payload.expected_version, versionFor(standaloneDocument.id));
          standaloneDocument.content = payload.html;
          advanceVersion(standaloneDocument.id);
        }
        return json({ review_case_id: standaloneDocument.id,
          html_file_id: standaloneDocument.fileId, html_filename: item.filename, display_name: item.title,
          html: standaloneDocument.content, html_version: versionFor(standaloneDocument.id),
          created_at: createdAt, update_at: createdAt });
      }
      const privateReview = legacyPrivatePaths.get(path);
      if (method === 'GET' && privateReview) {
        const review = materials.find(item => item.id === privateReview.review.id);
        if (actorId !== privateReview.review.ownerId || !review) return json({ message: 'Document not found' }, 404);
        const content = privateReview === originalReviewed ? legacyHtml : memberLegacyHtml;
        if (path.endsWith('/download')) return request.respond({ status: 200, contentType: 'text/html', body: content });
        if (path.endsWith('/messages')) return json({ items: [{
          review_case_id: review.htmlDocumentId, id: 'legacy-history', sequence: 1,
          role: 'assistant', content: privateReview === originalReviewed ? legacyHistory : memberLegacyHistory, status: 'complete', created_at: createdAt,
        }], has_more: false });
        return json({ review_case_id: review.htmlDocumentId,
          html_file_id: privateReview.html.sourceId, html_filename: privateReview.html.filename,
          html: content, html_version: versionFor(review.htmlDocumentId),
          display_name: review.title,
          created_at: createdAt, update_at: createdAt });
      }
      if (path === '/api/library' && method === 'GET') {
        if (failListingAfterDelete) {
          failListingAfterDelete = false;
          return json({ error: listingAfterDeleteError }, 503);
        }
        const id = (url.searchParams.get('id') || '').trim();
        const title = (url.searchParams.get('title') || '').trim().toLowerCase();
        const uploader = (url.searchParams.get('uploader') || '').trim().toLowerCase();
        const selectedUploaders = url.searchParams.getAll('uploader_name');
        const displayUploader = item => item.uploaderName?.trim() || '原始文档';
        const documentTypes = url.searchParams.getAll('document_type');
        const intakeSources = url.searchParams.getAll('intake_source');
        const page = Number(url.searchParams.get('page') || 1);
        const size = Number(url.searchParams.get('size') || 10);
        const matching = materials.filter(item =>
          (!id || item.id === id)
          && (item.title || item.filename).toLowerCase().includes(title)
          && displayUploader(item).toLowerCase().includes(uploader)
          && (!selectedUploaders.length || selectedUploaders.includes(displayUploader(item)))
          && (!documentTypes.length || documentTypes.includes(item.documentType ?? 'uncategorized'))
          && (!intakeSources.length || intakeSources.includes(item.intakeSource ?? 'unrecorded')));
        const start = (page - 1) * size;
        return json({ items: matching.slice(start, start + size).map(item => forActor(item)), total: matching.length, page, size,
          ...(!id && { uploaderNames: [...new Set(materials.map(displayUploader))].sort() }),
          counts: Object.fromEntries(['file', 'reference'].map(kind => [kind, materials.filter(item => item.source === kind).length])) });
      }
      if (path === '/api/library/import' && method === 'POST') return json({ files: 4 });
      if (path === '/api/library/files' && method === 'POST') {
        const attempt = writes.filter(value => value === 'POST /api/library/files').length;
        if (attempt === 1) { await uploadFailure; return json({ message: 'Controlled upload failure; please retry.' }, 503); }
        const uploaded = attempt === 2
          ? [material('file:fixture-upload', 'file', 'only-upload.html', 'text/html', {
              documentType: 'business', uploaderName: actorName, intakeSource: 'manual_upload',
            })]
          : attempt === 3 ? [sameNameUpload.pdf, sameNameUpload.html].map(item => ({
              ...item, documentType: 'contract', uploaderName: actorName, intakeSource: 'manual_upload',
            }))
          : [material('file:' + memberUploadHash, 'file', 'member-upload.html', 'text/html', {
              ownerId: actorId, documentType: 'report', uploaderName: currentActorName(), intakeSource: 'manual_upload',
            })];
        materials = [...uploaded, ...materials];
        return json({ items: uploaded.map(item => forActor(item)), skipped: [] });
      }
      if (path.startsWith('/api/library/items/')) {
        const download = path.endsWith('/download');
        const savingHtml = path.endsWith('/html') && method === 'PUT';
        const retryingIndex = path.endsWith('/index-retry') && method === 'POST';
        const requestedId = path.slice('/api/library/items/'.length).replace(/\/(download|html|index-retry)$/, '');
        const id = [originalReviewed, memberReviewed].find(fixture => fixture.html.id === requestedId)?.review.id ?? requestedId;
        const document = standaloneDocuments.find(value => value.itemId === id);
        const item = materials.find(value => value.id === id);
        if (!item) return json({ error: 'Unknown fixture material' }, 404);
        if (retryingIndex) {
          if (!forActor(item).canRename) return json({ message: 'Fixture retry denied' }, 403);
          if (indexStatuses.get(id) !== 'failed') return json({ message: 'Index already changed' }, 409);
          indexStatuses.set(id, 'queued');
          return json({ status: 'queued' }, 202);
        }
        if (savingHtml) {
          if (!item.htmlDocumentId || !forActor(item).canEdit) return json({ message: 'Fixture edit denied' }, 403);
          const { html, expected_version } = JSON.parse(request.postData());
          assert.equal(expected_version, versionFor(item.htmlDocumentId));
          if (document) document.content = html;
          else if (id === originalReviewed.review.id) legacyHtml = html;
          else return json({ message: 'Unknown document' }, 404);
          advanceVersion(item.htmlDocumentId);
          return json({ item: forActor(item), content: html });
        }
        if (method === 'PATCH') {
          if (!forActor(item).canRename) return json({ message: 'Fixture rename denied' }, 403);
          const payload = JSON.parse(request.postData());
          assert.deepEqual(Object.keys(payload), ['title']);
          renameCalls.push({ id, title: payload.title });
          if (renameCalls.length === 1) { await renameFailure; return json({ message: 'Controlled rename failure; please retry.' }, 503); }
          if (payload.title === 'Identity change waiting') { await lateRename; return request.abort().catch(() => {}); }
          const renamed = { ...item, title: payload.title };
          materials = materials.map(value => value.id === id ? renamed : value);
          return json({ item: forActor(renamed) });
        }
        if (method === 'DELETE') {
          if (!forActor(item).canDelete) return json({ message: 'Fixture deletion denied' }, 403);
          if (id === standaloneUploadId) {
            standaloneDeleteAttempts++;
            if (standaloneDeleteAttempts === 1) return json({ error: standaloneDeleteError }, 409);
            failListingAfterDelete = true;
          }
          materials = materials.filter(value => value.id !== id);
          return request.respond({ status: 204 });
        }
        const extension = item.filename.slice(item.filename.lastIndexOf('.'));
        const name = item.title || item.filename;
        const downloadName = name.toLowerCase().endsWith(extension.toLowerCase()) ? name : name + extension;
        const htmlContent = document ? document.content
          : id === originalReviewed.review.id ? legacyHtml
          : id === memberReviewed.review.id ? memberLegacyHtml : sourceHtml;
        if (download) return request.respond({ status: 200, contentType: item.fileType,
          headers: { 'Content-Disposition': (url.searchParams.get('inline') === 'true' && item.fileType === 'application/pdf'
            ? "inline; filename*=UTF-8''" : "attachment; filename*=UTF-8''") + encodeURIComponent(downloadName) },
          body: item.fileType === 'application/pdf' ? '%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\n%%EOF' : item.source === 'reference' ? text : htmlContent });
        const content = item.fileType === 'text/html' ? htmlContent : item.source === 'reference' ? text : null;
        return json({ item: forActor(item, { detail: true }), content });
      }
      unexpected.push(method + ' ' + path);
      return json({ error: 'Unexpected fixture API' }, 500);
    }
    if (url.origin !== origin && ['fetch', 'xhr', 'image'].includes(request.resourceType())) {
      unexpected.push(request.url()); return request.abort();
    }
    return request.continue();
  })().catch(error => errors.push(error.message)); });
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  const row = id => '.ant-table-row[data-row-key="' + id + '"]';
  const moreAction = id => row(id) + ' wt-button[aria-label="更多操作"]';
  const moreActionDisabled = id => page.$eval(moreAction(id), button => button.getAttribute('aria-disabled'));
  const visibleTooltip = '.ant-tooltip:not(.ant-tooltip-hidden)';
  const waitForTooltip = text => page.waitForFunction((selector, expected) =>
    [...document.querySelectorAll(selector + ' .ant-tooltip-inner')].some(tooltip => tooltip.textContent.trim() === expected),
  {}, visibleTooltip, text);
  const waitForSuccessNotification = (message, previous = null) => page.waitForFunction((expected, earlier) =>
    [...document.querySelectorAll('wt-notification')].find(notice =>
      notice !== earlier && notice.type === 'success' && notice.message === expected),
  { timeout: 8000 }, message, previous);
  async function press(selector, label, control = 'wt-button') {
    const handle = await page.waitForFunction((buttons, text) => [...document.querySelectorAll(buttons)]
      .find(element => (element.getAttribute('aria-label') || element.textContent).replace(/\s/g, '') === text.replace(/\s/g, '')
        && element.getClientRects().length && !element.disabled && element.getAttribute('aria-disabled') !== 'true'), {}, `${selector} ${control}`, label);
    await handle.asElement().focus();
    await page.keyboard.press('Enter');
    await handle.dispose();
  }
  const pressConfirmation = label => press('.ant-modal-confirm .ant-modal-confirm-btns', label, 'button');
  async function mousePress(selector, label) {
    const handle = await page.waitForFunction((parent, text) => [...document.querySelectorAll(parent)]
      .find(element => (element.getAttribute('aria-label') || element.textContent).replace(/\s/g, '') === text.replace(/\s/g, '')
        && element.getClientRects().length && !element.disabled), {}, selector, label);
    await handle.asElement().scrollIntoView();
    const point = await page.waitForFunction(async element => {
      const box = element.getBoundingClientRect();
      if (box.width === 0 || box.height === 0) return false;
      for (let frame = 0; frame < 3; frame++) {
        await new Promise(resolve => requestAnimationFrame(resolve));
        const next = element.getBoundingClientRect();
        if (next.left !== box.left || next.top !== box.top || next.width !== box.width || next.height !== box.height) return false;
      }
      const x = box.left + box.width / 2;
      const y = box.top + box.height / 2;
      return element.contains(document.elementFromPoint(x, y)) ? { x, y } : false;
    }, {}, handle);
    const { x, y } = await point.jsonValue();
    await point.dispose();
    await page.mouse.click(x, y);
    console.log('Mouse click events: ' + JSON.stringify(await page.evaluate(() => window.__libraryClickEvents.slice(-3))));
    await handle.dispose();
  }
  const waitRow = id => page.waitForSelector(row(id));
  const waitIndexStatus = (id, label) => page.waitForFunction((selector, expected) =>
    document.querySelector(selector)?.textContent.trim() === expected,
  { timeout: 10000 }, row(id) + ' .library-index-status .ant-tag', label);
  await waitIndexStatus(html.id, '失败');
  await waitIndexStatus(pdf.id, '未提取到正文');
  await waitIndexStatus(originalReviewed.review.id, '构建中');
  await waitIndexStatus(originalPdf.id, '排队中');
  await waitIndexStatus(otherReference.id, '向量索引未启用');
  await waitIndexStatus(background.id, '未同步');
  assert.equal(await page.$(row(pdf.id) + ' .library-index-status button'), null);
  const actionMenu = '.library-row-dropdown:not(.ant-dropdown-hidden) [role="menu"]';
  const rowMenuItems = actionMenu + ' [role="menuitem"]';
  async function chooseRowAction(id, label) {
    await press(row(id), '更多操作');
    await page.waitForSelector(actionMenu, { visible: true });
    await mousePress(rowMenuItems, label);
    await page.waitForSelector(actionMenu, { hidden: true });
  }
  async function assertDownloadOnlyMenu(id) {
    await press(row(id), '更多操作');
    await page.waitForSelector(actionMenu, { visible: true });
    assert.deepEqual(await page.$$eval(rowMenuItems, items => items.map(item => item.textContent.trim())), ['下载']);
    await page.keyboard.press('Escape');
    await page.waitForSelector(actionMenu, { hidden: true });
  }
  async function openRename(id, keyboard = false) {
    if (keyboard) {
      await press(row(id), '更多操作');
      await page.waitForSelector(actionMenu, { visible: true });
      await page.waitForFunction(selector => document.querySelector(selector)?.contains(document.activeElement), {}, actionMenu);
      await page.keyboard.press('Home');
      await page.keyboard.press('Enter');
    } else await chooseRowAction(id, '重命名');
    await page.waitForSelector('.library-rename-modal', { visible: true });
    await page.waitForFunction(() => document.activeElement?.id === 'library-rename-title');
  }
  async function enterRenameTitle(value) {
    await page.focus('#library-rename-title');
    await page.keyboard.down('Control'); await page.keyboard.press('KeyA'); await page.keyboard.up('Control');
    await page.keyboard.press('Backspace');
    await page.type('#library-rename-title', value);
  }
  async function chooseDocumentType(label) {
    await page.click('.library-upload-modal .ant-select-selector');
    await page.waitForSelector('.ant-select-dropdown:not(.ant-select-dropdown-hidden)', { visible: true });
    const labels = ['法律法规', '判例文书', '合同协议', '研究报告', '业务文档', '其他'];
    assert.ok(labels.includes(label));
    await page.keyboard.press('Home');
    for (let index = 0; index < labels.indexOf(label); index++) await page.keyboard.press('ArrowDown');
    await page.keyboard.press('Enter');
    await page.waitForFunction(text => document.querySelector('.library-upload-modal .ant-select-selection-item')?.textContent === text, {}, label);
  }
  async function openLibraryReview(item) {
    const expectedPath = '/human-loop/' + encodeURIComponent(item.id);
    await press(row(item.id), workspaceAction(item));
    const opened = await page.evaluate(() => window.__libraryOpened.at(-1));
    assert.deepEqual(opened, [expectedPath, '_blank', 'noopener,noreferrer']);
    assert.equal(new URL(page.url()).pathname, '/files-center', 'Opening a review must leave the Data Bank tab in place');
    assert.equal(await page.$('.library-preview-modal'), null, 'Opening a review must not show the old preview dialog');
    await page.goto(origin + opened[0], { waitUntil: 'domcontentloaded' });
  }
  async function openReadOnlyReview(item) {
    await openLibraryReview(item);
    await page.waitForSelector('.library-material-review');
    assert.equal(await page.$('.app-navigation'), null, 'Read-only reviews must use the full workspace');
  }
  const richEditor = '.document-page__editor .ProseMirror[contenteditable="true"]';
  async function waitForEditableHtml(path, text) {
    await page.waitForFunction((selector, expectedPath, content) => location.pathname === expectedPath
      && document.querySelector(selector)?.textContent.includes(content), {}, richEditor, path, text);
  }
  async function saveHtmlFromEditor(text, endpoint) {
    await page.click(richEditor);
    await page.keyboard.press('End');
    await page.keyboard.type(text);
    const saveResponse = page.waitForResponse(response => response.request().method() === 'PUT'
      && decodeURIComponent(new URL(response.url()).pathname) === endpoint);
    await press('.document-page__content-title', 'Save');
    assert.equal((await saveResponse).status(), 200);
    await page.waitForFunction(() => document.querySelector('[aria-label="文档保存状态"]')?.textContent.trim() === '已保存'
      && document.querySelector('.document-page__content-title wt-button[title="Save HTML"]')?.getAttribute('aria-busy') === 'false');
  }
  async function openStandalonePdf(pdfId, beforeRequests) {
    const header = '.document-page__content-title';
    const label = 'Open PDF in a new tab';
    const action = header + ' wt-button[aria-label="' + label + '"]';
    await page.waitForSelector(action + ':not([aria-disabled="true"])', { visible: true });
    await page.hover(action);
    await waitForTooltip(label);
    await page.waitForFunction((headerSelector, actionSelector, tooltipSelector, text) => {
      const tooltip = [...document.querySelectorAll(tooltipSelector + ' .ant-tooltip-inner')]
        .find(element => element.textContent.trim() === text);
      const headerBox = document.querySelector(headerSelector)?.getBoundingClientRect();
      const actionBox = document.querySelector(actionSelector)?.getBoundingClientRect();
      const tipBox = tooltip?.getBoundingClientRect();
      return tipBox && actionBox && headerBox && tipBox.right <= actionBox.left && tipBox.bottom <= headerBox.bottom;
    }, { timeout: 5000 }, header, action, visibleTooltip, label);
    await press(header, label);
    const url = pdfPreviewPath(pdfId);
    assert.deepEqual(await page.evaluate(() => window.__libraryOpened), [[url, '_blank', 'noopener,noreferrer']]);
    assert.equal(await page.$('.library-material-review iframe, .library-material-review object, .library-material-review embed'), null,
      'The PDF workspace must open the document in a separate tab');
    const sourcePath = 'GET /api/library/items/' + pdfId;
    assert.ok(!requests.slice(beforeRequests).some(value => value.startsWith(sourcePath + '/download')),
      'The current tab must defer PDF downloads to the new tab');
  }
  async function assertNoPdfAction() {
    assert.equal(await page.$('.document-page__content-title wt-button[aria-label*="PDF"]'), null,
      'An HTML workspace must not offer an action for a PDF');
  }
  async function closeMaterialReview() {
    await page.evaluate(() => { window.close = () => { window.__libraryCloseRequested = true; }; });
    await page.click('button[aria-label="Close document"]');
    await page.waitForFunction(() => location.pathname === '/files-center' && window.__libraryCloseRequested);
  }
  const cdp = await page.createCDPSession();
  await cdp.send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: directory });
  await waitRow(reference.id);
  await waitRow(otherReference.id);
  const tableBody = '.files-center-container .ant-table-content';
  const expectNoVerticalOverflow = () => page.waitForFunction(selector => {
    const body = document.querySelector(selector);
    return body && body.clientHeight > 0 && body.scrollHeight === body.clientHeight
      && body.offsetWidth === body.clientWidth && getComputedStyle(body).overflowY === 'auto';
  }, { timeout: 5000 }, tableBody);
  await page.setViewport({ width: 1560, height: 530 });
  await page.waitForFunction(selector => {
    const body = document.querySelector(selector);
    return body && body.scrollHeight > body.clientHeight;
  }, { timeout: 5000 }, tableBody);
  const scrollLayout = () => page.evaluate(selector => {
    const body = document.querySelector(selector);
    const top = element => element.getBoundingClientRect().top;
    const heading = document.querySelector('.top-header');
    const tableHeader = body.querySelector('.ant-table-thead');
    const pagination = document.querySelector('.pagination-container');
    return {
      bodyTop: body.scrollTop,
      rowTop: top(body.querySelector('.ant-table-row')),
      headingTop: top(heading),
      columnHeaderTop: top(tableHeader),
      paginationTop: top(pagination),
      tableAreaTop: document.querySelector('.table-area').scrollTop,
      pageTop: window.scrollY,
    };
  }, tableBody);
  const beforeScroll = await scrollLayout();
  await page.hover(tableBody);
  await page.mouse.wheel({ deltaY: 420 });
  await page.waitForFunction(selector => document.querySelector(selector).scrollTop > 0, {}, tableBody);
  const afterScroll = await scrollLayout();
  assert.ok(afterScroll.rowTop < beforeScroll.rowTop, 'Wheel scrolling must move the table rows');
  for (const key of ['headingTop', 'columnHeaderTop', 'paginationTop', 'tableAreaTop', 'pageTop']) {
    assert.equal(afterScroll[key], beforeScroll[key], key + ' must stay in place while the body scrolls');
  }
  await page.$eval(tableBody, body => { body.scrollTop = 0; });
  await page.setViewport({ width: 1560, height: 1000 });
  await expectNoVerticalOverflow();
  const headers = await page.$$eval('.ant-table-thead th', cells => cells.map(cell => cell.textContent.trim()));
  assert.deepEqual(headers.slice(0, 2), ['ID', 'Title']);
  assert.ok(headers.includes('Last Modified'));
  assert.ok(!headers.includes('更新时间'));
  function modifiedCell(id) {
    return page.$eval(row(id) + ' .library-record-modification', cell => ({
      timestamp: cell.querySelector('time')?.dateTime,
      timeLines: [...cell.querySelectorAll('time > span')].map(line => line.textContent),
      modifierLabel: cell.querySelector('.library-record-modifier')?.getAttribute('aria-label'),
      initials: cell.querySelector('.library-modifier-avatar')?.textContent,
      userIcon: Boolean(cell.querySelector('.library-modifier-avatar svg[data-icon="user"]')),
    }));
  }
  const modified = await modifiedCell(html.id);
  assert.equal(modified.timestamp, lastModifiedAt);
  assert.equal(modified.modifierLabel, '最后修改者 @editor-maya');
  assert.equal(modified.initials, 'EM');
  assert.equal(modified.userIcon, false);
  assert.equal(modified.timeLines.length, 2);
  assert.match(modified.timeLines[0], /^\d{4}-\d{2}-\d{2}$/);
  assert.match(modified.timeLines[1], /^\d{2}:\d{2}:\d{2}$/);
  const legacyModified = await modifiedCell(pdf.id);
  assert.equal(legacyModified.timestamp, createdAt);
  assert.equal(legacyModified.modifierLabel, '已有记录暂无修改者');
  assert.equal(legacyModified.initials, '');
  assert.equal(legacyModified.userIcon, true);
  const modifier = row(html.id) + ' .library-record-modifier';
  await page.hover(modifier);
  await waitForTooltip('@editor-maya');
  await page.mouse.move(0, 0);
  await page.waitForSelector(visibleTooltip, { hidden: true });
  await page.focus(modifier);
  await waitForTooltip('@editor-maya');
  await page.$eval(modifier, element => element.blur());
  await page.waitForSelector(visibleTooltip, { hidden: true });
  await page.$eval(tableBody, body => { body.scrollLeft = 0; });
  await page.screenshot({ path: directory + 'data-bank-last-modified.png', fullPage: true, waitForFonts: false });
  const idColumnWidth = await page.$eval('.ant-table-thead th:first-child', cell => cell.getBoundingClientRect().width);
  const idCellWidth = await page.$eval('.ant-table-row td:first-child', cell => cell.getBoundingClientRect().width);
  assert.ok(Math.abs(idColumnWidth - idCellWidth) < 1, 'The ID header must align with its data cells');
  const idCellSelector = id => row(id) + ' td:first-child .library-record-id';
  for (const id of [pdf.id, originalPdf.id, originalReviewed.review.id, reference.id, background.id]) {
    assert.match(id, /^[0-9a-f]{12}$/);
    const idCell = await page.$eval(idCellSelector(id), element => {
      const { whiteSpace, textOverflow } = getComputedStyle(element);
      return {
        text: element.textContent.trim(), title: element.getAttribute('title') ?? '',
        clips: element.scrollWidth > element.clientWidth, whiteSpace, textOverflow,
      };
    });
    assert.deepEqual(idCell, { text: id, title: '', clips: false, whiteSpace: 'nowrap', textOverflow: 'ellipsis' });
  }
  const reviewIdCell = idCellSelector(originalReviewed.review.id);
  assert.equal(await page.$eval(reviewIdCell, element => element.tabIndex), 0, 'ID tooltip must be reachable with Tab');
  await page.hover(reviewIdCell);
  await waitForTooltip(originalReviewed.review.id);
  await page.mouse.move(0, 0);
  await page.waitForSelector(visibleTooltip, { hidden: true });
  await page.focus(reviewIdCell);
  await waitForTooltip(originalReviewed.review.id);
  await page.$eval(reviewIdCell, element => element.blur());
  await page.waitForSelector(visibleTooltip, { hidden: true });
  assert.ok(['File Type', 'Type', 'Uploader', 'Source'].every(label => headers.includes(label)));
  assert.equal(headers.includes('来源'), false);
  const intakeSourceLabel = id => page.$eval(row(id) + ' .ant-tag', tag => tag.textContent.trim());
  assert.equal(await intakeSourceLabel(originalReviewed.review.id), '已有文档同步');
  assert.equal(await intakeSourceLabel(reference.id), '检索导入');
  assert.equal(await intakeSourceLabel(pdf.id), '来源未记录');
  assert.equal(await intakeSourceLabel(html.id), '来源未记录');
  assert.equal(await intakeSourceLabel(otherReference.id), '来源未记录');
  assert.match(await page.$eval(row(pdf.id), element => element.textContent), /未分类.*原始文档/);
  assert.equal(await page.$$eval('.ant-table-row', rows => rows.filter(row => row.cells[2]?.textContent.trim() === '文本').length), 2,
    'References with equal bodies must remain separate entries');
  assert.equal(await page.$('.library-source-count'), null, 'Reference entries must not display a grouped-source badge');
  assert.equal(await page.$(row(publicId('reference:fixture-synthetic'))), null, 'Demonstration references must not enter the formal library');
  assert.equal(await page.$$eval('.library-record-title small', labels => labels.some(label => label.textContent.includes('合成演示资料'))), false);
  const measureColumns = () => page.evaluate(() => {
    const headers = [...document.querySelectorAll('.ant-table-thead th')];
    const headerWidth = label => headers.find(cell => cell.textContent.trim() === label)?.getBoundingClientRect().width;
    return {
      width: headerWidth('Action'),
      nameWidth: headerWidth('Title'),
      rows: [...document.querySelectorAll('.ant-table-row')].map(row => row.lastElementChild.getBoundingClientRect().width),
    };
  });
  const actionColumn = await measureColumns();
  assert.ok(actionColumn.width >= 120 && actionColumn.width <= 160, 'Desktop actions must stay in a compact column around 140px: ' + actionColumn.width);
  assert.ok(actionColumn.rows.every(width => Math.abs(width - actionColumn.width) < 2), 'Every action cell must align with its fixed-width header');
  const actionButtons = await page.$$eval('.library-record-actions wt-button', buttons => buttons.map(button => ({
    label: button.getAttribute('aria-label'), text: button.textContent.trim(),
    role: button.getAttribute('role'), icon: Boolean(button.querySelector('svg')), styled: button.classList.contains('library-icon-action'),
  })));
  assert.ok(actionButtons.length > 0);
  for (const button of actionButtons) {
    assert.ok(['编辑文档', '人工审核', '预览', '问这份资料', '更多操作'].includes(button.label), 'Actions must expose a meaningful accessible name');
    assert.equal(button.text, '', 'Row actions must display icons without persistent labels');
    assert.equal(button.role, 'button');
    assert.equal(button.icon, true, 'An icon action must render its icon');
    assert.equal(button.styled, true);
  }
  const rowWorkspaceActions = await page.$$eval('.ant-table-row', rows => rows.map(row => ({
    id: row.dataset.rowKey,
    actions: [...row.querySelectorAll('wt-button[aria-label="编辑文档"], wt-button[aria-label="人工审核"], wt-button[aria-label="预览"]')]
      .map(button => button.getAttribute('aria-label')),
    ask: row.querySelectorAll('wt-button[aria-label="问这份资料"]').length,
  })));
  assert.ok(rowWorkspaceActions.length > 0);
  for (const { id, actions, ask } of rowWorkspaceActions) {
    const item = materials.find(item => item.id === id);
    assert.ok(item, 'Each rendered row must map to a fixture material');
    assert.deepEqual(actions, [workspaceAction(item)], 'Each material must expose the action for its type and edit permission');
    assert.equal(ask, 1, 'Each material must expose a single scoped Assistant action');
  }
  assert.equal(await page.$eval('.header-title', element => element.textContent), 'Data Bank');
  assert.equal(await page.$eval('.app-navigation a[href="/files-center"]', element => element.getAttribute('aria-label')), 'Data Bank');
  assert.deepEqual(writes, [], 'Reading Data Bank must never import or write automatically');
  assert.equal(await page.$(row('citation:fixture-citation')), null, 'Conversation materials must not appear in Data Bank');
  assert.equal(await page.$$eval('.library-record-actions wt-button', buttons => buttons.some(button => button.getAttribute('aria-label') === '来源会话')), false);
  assert.equal(await page.$('.library-filters'), null, 'Filters must not use a separate row above the table');
  const idFilter = '.ant-table-thead button[aria-label="按ID筛选"]';
  const nameFilter = '.ant-table-thead button[aria-label="按Title筛选"]';
  const uploaderFilter = '.ant-table-thead button[aria-label="按Uploader筛选"]';
  const typeFilter = '.ant-table-thead button[aria-label="按Type筛选"]';
  const sourceFilter = '.ant-table-thead button[aria-label="按Source筛选"]';
  const typeDialog = '[role="dialog"][aria-label="筛选Type"]';
  const sourceDialog = '[role="dialog"][aria-label="筛选Source"]';
  const idDialog = '[role="dialog"][aria-label="筛选ID"]';
  const idInput = idDialog + ' input[aria-label="完整ID"]';
  const uploaderDialog = '[role="dialog"][aria-label="筛选Uploader"]';
  const uploaderInput = uploaderDialog + ' input[aria-label="Search uploader"]';
  await page.waitForSelector(idFilter);
  await page.waitForSelector(nameFilter);
  await page.waitForSelector(typeFilter);
  await page.waitForSelector(sourceFilter);
  function waitForListing({ pageNumber = '1', id = null, title = null, uploaders = [], documentTypes = [], intakeSources = [] } = {}) {
    const expectedUploaders = JSON.stringify([...uploaders].sort());
    const expectedTypes = JSON.stringify([...documentTypes].sort());
    const expectedSources = JSON.stringify([...intakeSources].sort());
    return page.waitForRequest(request => {
      const url = new URL(request.url());
      return request.method() === 'GET' && url.pathname === '/api/library'
        && url.searchParams.get('page') === pageNumber
        && (url.searchParams.get('id') || null) === id
        && (url.searchParams.get('title') || null) === title
        && JSON.stringify(url.searchParams.getAll('uploader_name').sort()) === expectedUploaders
        && JSON.stringify(url.searchParams.getAll('document_type').sort()) === expectedTypes
        && JSON.stringify(url.searchParams.getAll('intake_source').sort()) === expectedSources;
    });
  }
  async function waitForVisibleRows(...ids) {
    await page.waitForFunction(expected => {
      const actual = [...document.querySelectorAll('.ant-table-row')].map(element => element.getAttribute('data-row-key'));
      return JSON.stringify(actual) === JSON.stringify(expected);
    }, {}, ids);
  }
  const listingCount = () => requests.filter(request => request.startsWith('GET /api/library?')).length;
  async function openChoiceFilter(trigger, dialog) {
    await page.click(trigger);
    await page.waitForSelector(dialog, { visible: true });
    await page.waitForFunction(selector => document.activeElement === document.querySelector(selector + ' input'), {}, dialog);
  }
  async function waitForChoiceSelection(dialog, ...labels) {
    await page.waitForFunction((selector, expected) => {
      const checked = [...document.querySelectorAll(selector + ' input[type="checkbox"]:checked')]
        .map(input => input.labels[0]?.textContent.trim());
      return JSON.stringify(checked.sort()) === JSON.stringify(expected);
    }, {}, dialog, [...labels].sort());
  }
  async function applyFilter(dialog, filters) {
    await Promise.all([waitForListing(filters), mousePress(dialog + ' button', '筛选')]);
    await page.waitForSelector(dialog, { hidden: true });
  }
  async function openIdFilter() {
    // Activate with the keyboard so the preceding ID tooltip cannot intercept a pointer click.
    await page.focus(idFilter);
    await page.keyboard.press('Enter');
    await page.waitForFunction(selector => document.activeElement === document.querySelector(selector), {}, idInput);
  }
  assert.equal(await page.$(row(reportMatch.id)), null, 'Matching fixtures must begin outside the first page');
  const secondPage = waitForListing({ pageNumber: '2' });
  await page.click('.ant-pagination-item-2');
  await secondPage;
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, contractMatch.id, syncedReportMatch.id);

  const beforeIdFilter = listingCount();
  await page.hover(idCellSelector(reportMatch.id));
  await waitForTooltip(reportMatch.id);
  const displayedId = await page.$eval(visibleTooltip + ' .ant-tooltip-inner', tooltip => tooltip.textContent.trim());
  assert.equal(displayedId, reportMatch.id);
  await page.mouse.move(0, 0);
  await page.waitForSelector(visibleTooltip, { hidden: true });
  await openIdFilter();
  await page.type(idInput, `  ${displayedId}  `);
  assert.equal(listingCount(), beforeIdFilter, 'Typing an ID must only update the draft');
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, contractMatch.id, syncedReportMatch.id);
  await applyFilter(idDialog, { id: displayedId });
  await waitForVisibleRows(reportMatch.id);
  assert.equal(listingCount(), beforeIdFilter + 1, 'Applying the full shown ID must make one request and reset the page');

  const partialId = displayedId.slice(0, -1);
  await openIdFilter();
  await page.keyboard.down('Control');
  await page.keyboard.press('KeyA');
  await page.keyboard.up('Control');
  await page.keyboard.press('Backspace');
  await page.type(idInput, partialId);
  await applyFilter(idDialog, { id: partialId });
  await waitForVisibleRows();
  await expectNoVerticalOverflow();
  await openIdFilter();
  await Promise.all([waitForListing(), mousePress(idDialog + ' button', '清除')]);
  await waitForVisibleRows(...baseMaterials.map(item => item.id), ...filterFillers.map(item => item.id));

  await Promise.all([waitForListing({ pageNumber: '2' }), page.click('.ant-pagination-item-2')]);
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, contractMatch.id, syncedReportMatch.id);

  await page.click(uploaderFilter);
  await page.waitForSelector(uploaderInput, { visible: true });
  const uploaderOptions = uploaderDialog + ' .library-checkbox-filter__options label';
  const visibleUploaders = () => page.$$eval(uploaderOptions, labels => labels.map(label => label.textContent.trim()));
  assert.deepEqual(await visibleUploaders(), [actorName, 'Reviewer Nina', '原始文档']);
  const beforeUploaderSearch = listingCount();
  await page.type(uploaderInput, '  Library FIXTURE  ');
  assert.deepEqual(await visibleUploaders(), [actorName]);
  await mousePress(uploaderOptions, actorName);
  await page.$eval(uploaderInput, input => { input.focus(); input.select(); });
  await page.type(uploaderInput, 'NINA');
  assert.deepEqual(await visibleUploaders(), ['Reviewer Nina']);
  await mousePress(uploaderOptions, 'Reviewer Nina');
  assert.equal(listingCount(), beforeUploaderSearch, 'Search and checkbox changes are drafts until applied');
  await applyFilter(uploaderDialog, { uploaders: [actorName, 'Reviewer Nina'] });
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id);
  await page.click(uploaderFilter);
  await waitForChoiceSelection(uploaderDialog, actorName, 'Reviewer Nina');
  await mousePress(uploaderDialog + ' button', '清除');
  await applyFilter(uploaderDialog);
  await waitForVisibleRows(...baseMaterials.map(item => item.id), ...filterFillers.map(item => item.id));
  await Promise.all([waitForListing({ pageNumber: '2' }), page.click('.ant-pagination-item-2')]);
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, contractMatch.id, syncedReportMatch.id);

  const beforeSourceFilter = listingCount();
  const intakeSources = ['manual_upload', 'unrecorded'];
  await openChoiceFilter(sourceFilter, sourceDialog);
  assert.deepEqual(await page.$$eval(sourceDialog + ' input[type="checkbox"]', inputs =>
    inputs.map(input => input.labels[0]?.textContent.trim()).sort()),
  ['手动上传', '已有文档同步', '检索导入', '来源未记录'].sort());
  await mousePress(sourceDialog + ' label', '手动上传');
  await mousePress(sourceDialog + ' label', '来源未记录');
  await waitForChoiceSelection(sourceDialog, '手动上传', '来源未记录');
  assert.equal(listingCount(), beforeSourceFilter, 'Checking intake sources must only update the draft');
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, contractMatch.id, syncedReportMatch.id);
  await applyFilter(sourceDialog, { intakeSources });
  await waitForVisibleRows(originalPdf.id, pdf.id, html.id, otherReference.id, ...filterFillers.map(item => item.id), reportMatch.id, uncategorizedMatch.id);
  await page.waitForSelector('.ant-pagination-item-1.ant-pagination-item-active');
  assert.equal(listingCount(), beforeSourceFilter + 1, 'Applying two intake sources must make one request and reset the page');

  await Promise.all([waitForListing({ pageNumber: '2', intakeSources }), page.click('.ant-pagination-item-2')]);
  await waitForVisibleRows(contractMatch.id);

  const titleInput = 'input[aria-label="Title Keywords"]';
  async function openNameFilter() {
    await page.click(nameFilter);
    await page.waitForFunction(selector => document.activeElement === document.querySelector(selector), {}, titleInput);
  }
  await openNameFilter();
  const filteredByTitle = waitForListing({ title: 'APPENDIX', intakeSources });
  await page.type(titleInput, '  APPENDIX  ');
  await page.keyboard.press('Enter');
  await filteredByTitle;
  await page.waitForSelector(titleInput, { hidden: true });
  await page.waitForSelector('.ant-pagination-item-1.ant-pagination-item-active');
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, contractMatch.id);

  const beforeTypeFilter = listingCount();
  const documentTypes = ['report', 'uncategorized'];
  await openChoiceFilter(typeFilter, typeDialog);
  await mousePress(typeDialog + ' label', '研究报告');
  await mousePress(typeDialog + ' label', '未分类');
  await waitForChoiceSelection(typeDialog, '研究报告', '未分类');
  assert.equal(listingCount(), beforeTypeFilter, 'Checking types must only update the draft');
  await applyFilter(typeDialog, { title: 'APPENDIX', documentTypes, intakeSources });
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id);
  assert.equal(listingCount(), beforeTypeFilter + 1, 'Applying two types must make one request');

  await openIdFilter();
  await page.type(idInput, syncedReportMatch.id);
  await applyFilter(idDialog, { id: syncedReportMatch.id, title: 'APPENDIX', documentTypes, intakeSources });
  await waitForVisibleRows();
  await openIdFilter();
  await Promise.all([
    waitForListing({ title: 'APPENDIX', documentTypes, intakeSources }),
    mousePress(idDialog + ' button', '清除'),
  ]);
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id);

  const beforeSourceClear = listingCount();
  await openChoiceFilter(sourceFilter, sourceDialog);
  await waitForChoiceSelection(sourceDialog, '手动上传', '来源未记录');
  await mousePress(sourceDialog + ' button', '清除');
  await waitForChoiceSelection(sourceDialog);
  assert.equal(listingCount(), beforeSourceClear, 'Clearing intake sources must only update the draft');
  await applyFilter(sourceDialog, { title: 'APPENDIX', documentTypes });
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, syncedReportMatch.id);
  assert.equal(listingCount(), beforeSourceClear + 1, 'Applying no checked sources must remove only the intake-source filter');

  const beforeTypeClear = listingCount();
  await openChoiceFilter(typeFilter, typeDialog);
  await mousePress(typeDialog + ' label', '研究报告');
  await waitForChoiceSelection(typeDialog, '未分类');
  await page.click(typeFilter);
  await page.waitForSelector(typeDialog, { hidden: true });
  await openChoiceFilter(typeFilter, typeDialog);
  await waitForChoiceSelection(typeDialog, '研究报告', '未分类');
  await mousePress(typeDialog + ' button', '清除');
  await waitForChoiceSelection(typeDialog);
  assert.equal(listingCount(), beforeTypeClear, 'Dismissing or clearing a draft must keep the applied filter');
  await applyFilter(typeDialog, { title: 'APPENDIX' });
  await waitForVisibleRows(reportMatch.id, uncategorizedMatch.id, contractMatch.id, syncedReportMatch.id);
  assert.equal(listingCount(), beforeTypeClear + 1, 'Applying no checked types must remove the type filter');

  materials = baseMaterials;
  await openNameFilter();
  await Promise.all([waitForListing(), mousePress('button', '清除')]);
  await waitForVisibleRows(...baseMaterials.map(item => item.id));
  assert.deepEqual(writes, [], 'Applying and clearing column filters must be read-only');

  const listingBeforeIndexRetry = listingCount();
  await press(row(html.id) + ' .library-index-status', '重试索引 standalone.html', 'button');
  await waitIndexStatus(html.id, '排队中');
  indexStatuses.set(html.id, 'building');
  await waitIndexStatus(html.id, '构建中');
  indexStatuses.set(html.id, 'ready');
  await waitIndexStatus(html.id, '已就绪');
  assert.equal(writes.filter(value => value === `POST /api/library/items/${html.id}/index-retry`).length, 1);
  assert.equal(listingCount(), listingBeforeIndexRetry, 'Index retry and poll must not reload the full listing');

  await press(row(html.id), '更多操作');
  await page.waitForSelector(actionMenu, { visible: true });
  const rowActionTrigger = row(html.id) + ' wt-button[aria-label="更多操作"]';
  assert.equal(await page.$eval(rowActionTrigger, button => button.getAttribute('aria-expanded')), 'true');
  await page.waitForFunction(selector => document.querySelector(selector)?.contains(document.activeElement), {}, actionMenu);
  await page.keyboard.press('Escape');
  await page.waitForSelector(actionMenu, { hidden: true });
  await page.waitForFunction(selector => document.querySelector(selector) === document.activeElement, {}, rowActionTrigger);
  await openRename(html.id, true);
  await enterRenameTitle('Cancelled rename');
  await press('.library-rename-modal', '取消');
  await page.waitForSelector('.library-rename-modal', { hidden: true });
  assert.deepEqual(renameCalls, [], 'Cancelling rename must not send PATCH');
  assert.equal(materials.find(item => item.id === html.id).title, html.title);

  await openRename(html.id);
  await enterRenameTitle('   ');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#library-rename-error', { visible: true });
  assert.match(await page.$eval('#library-rename-error', error => error.textContent), /请输入资料名称/);
  await enterRenameTitle('bad/name');
  await page.keyboard.press('Enter');
  await page.waitForSelector('#library-rename-error', { visible: true });
  assert.match(await page.$eval('#library-rename-error', error => error.textContent), /斜杠/);
  assert.deepEqual(renameCalls, [], 'Invalid names must not send PATCH');
  await enterRenameTitle('  Renamed standalone  ');
  await page.screenshot({ path: directory + 'data-bank-rename-dialog.png', fullPage: true, waitForFonts: false });
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelector('.library-rename-modal wt-button[aria-busy="true"]'));
  assert.equal(await page.$eval('#library-rename-title', input => input.disabled), true);
  await page.$eval('.library-rename-modal wt-button[aria-busy="true"]', button => button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })));
  assert.deepEqual(renameCalls, [{ id: html.id, title: 'Renamed standalone' }]);
  releaseRenameFailure();
  await page.waitForFunction(() => document.querySelector('#library-rename-error')?.textContent.includes('Controlled rename failure'));
  assert.equal(await page.$eval('#library-rename-title', input => input.value), '  Renamed standalone  ');
  await page.focus('#library-rename-title');
  const [renameNotification] = await Promise.all([
    waitForSuccessNotification('资料名称已更新。'),
    page.keyboard.press('Enter'),
  ]);
  const renameNotificationShownAt = await page.evaluate(() => performance.now());
  const renameNotificationLifetime = await page.waitForFunction((notice, shownAt) =>
    !notice.isConnected && performance.now() - shownAt, { timeout: 8000 }, renameNotification, renameNotificationShownAt);
  const lifetime = await renameNotificationLifetime.jsonValue();
  assert.ok(lifetime >= 2000 && lifetime <= 8000, `Rename success notification should dismiss after about 3s, observed ${lifetime}ms`);
  await renameNotificationLifetime.dispose();
  await renameNotification.dispose();
  await page.waitForSelector('.library-rename-modal', { hidden: true });
  await page.waitForFunction(selector => document.querySelector(selector)?.textContent.includes('Renamed standalone'), {}, row(html.id));
  const renamedHtml = materials.find(item => item.id === html.id);
  assert.deepEqual(renamedHtml, { ...html, title: 'Renamed standalone' }, 'Rename must only change the logical title');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitRow(html.id);
  assert.match(await page.$eval(row(html.id), element => element.textContent), /Renamed standalone/);
  await openNameFilter();
  await Promise.all([waitForListing({ title: 'Renamed standalone' }), page.type(titleInput, 'Renamed standalone').then(() => page.keyboard.press('Enter'))]);
  await waitForVisibleRows(html.id);
  await openNameFilter();
  await Promise.all([waitForListing(), mousePress('button', '清除')]);
  await waitForVisibleRows(...baseMaterials.map(item => item.id));

  await openRename(originalReviewed.review.id);
  await enterRenameTitle('Renamed legacy HTML');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.library-rename-modal', { hidden: true });
  await page.waitForFunction(selector => document.querySelector(selector)?.textContent.includes('Renamed legacy HTML'), {}, row(originalReviewed.review.id));
  assert.deepEqual(materials.find(item => item.id === originalReviewed.review.id), { ...originalReviewed.review, title: 'Renamed legacy HTML' });
  assert.deepEqual(materials.find(item => item.id === originalPdf.id), originalPdf, 'Renaming HTML must leave the same-name PDF intact');

  const fileTypeCell = id => page.$eval(row(id) + ' td:nth-child(3)', cell => cell.textContent.trim());
  assert.equal(await fileTypeCell(originalReviewed.review.id), 'HTML');
  assert.equal(await fileTypeCell(originalPdf.id), 'PDF');
  assert.equal(await moreActionDisabled(originalPdf.id), 'false', 'The owner can manage the independent archived PDF');
  assert.equal(await page.$(row(originalReviewed.html.id)), null, 'The current review HTML must appear only once');
  const reviewActions = await page.$$eval(row(originalReviewed.review.id) + ' wt-button', buttons => buttons.map(button => button.getAttribute('aria-label')));
  assert.deepEqual(reviewActions, ['编辑文档', '问这份资料', '更多操作']);
  await press(row(originalReviewed.review.id), '编辑文档');
  assert.deepEqual(await page.evaluate(() => window.__libraryOpened[0]), ['/human-loop/' + originalReviewed.review.id, '_blank', 'noopener,noreferrer']);
  await chooseRowAction(originalReviewed.review.id, '下载');
  for (let attempt = 0; attempt < 100 && !existsSync(directory + 'Renamed legacy HTML.html'); attempt++) await delay(100);
  assert.equal(readFileSync(directory + 'Renamed legacy HTML.html', 'utf8'), legacyHtml);

  const beforeStandaloneReviews = writes.length;
  for (const [item, label] of [[html, '编辑文档'], [pdf, '预览']]) {
    const button = row(item.id) + ` wt-button[aria-label="${label}"]`;
    await page.hover(button);
    await waitForTooltip(label);
    await page.mouse.move(0, 0);
    await page.waitForSelector(visibleTooltip, { hidden: true });
    await page.focus(button);
    await waitForTooltip(label);
    await page.$eval(button, element => element.blur());
    await page.waitForSelector(visibleTooltip, { hidden: true });
  }
  const beforePdf = requests.length;
  const tabsBeforePdf = await page.evaluate(() => window.__libraryOpened.length);
  await mousePress(row(pdf.id) + ' wt-button', '预览');
  assert.deepEqual(await page.evaluate(count => window.__libraryOpened.slice(count), tabsBeforePdf), [
    [pdfPreviewPath(pdf.id), '_blank', 'noopener,noreferrer'],
  ], 'A Data Bank PDF action must open the inline PDF URL directly');
  assert.equal(new URL(page.url()).pathname, '/files-center', 'The Data Bank must remain open in the current tab');
  assert.equal(await page.$('.library-preview-modal, .library-material-review'), null);
  assert.ok(!requests.slice(beforePdf).some(value => value.startsWith('GET /api/library/items/' + pdf.id)),
    'PDF preview must defer fetching the file to its new tab');

  const beforeBookmarkedPdf = requests.length;
  await page.goto(origin + '/human-loop/' + encodeURIComponent(pdf.id), { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.library-material-review');
  await openStandalonePdf(pdf.id, beforeBookmarkedPdf);
  await closeMaterialReview();

  await openReadOnlyReview(reference);
  await page.waitForSelector('.library-material-review__text');
  assert.equal(await page.$eval('.library-material-review__text', element => element.textContent), text);
  assert.equal(await page.$('.library-material-review__text script'), null);
  const sourceDetails = await page.$eval('.library-material-review__source', origin => origin.textContent);
  const source = reference.sources[0];
  for (const metadata of [source.sourceId, source.title, source.jurisdiction, String(source.year), source.topic]) {
    assert.ok(sourceDetails.includes(metadata), 'Reference review must retain ' + metadata);
  }
  assert.equal(await page.$$eval('.library-material-review__source dd', values => values.length), 5);
  assert.equal(sourceDetails.includes(otherReference.sourceId), false, 'The review must describe only the selected reference');
  assert.equal(writes.length, beforeStandaloneReviews, 'Opening previews must not create other records');
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await chooseRowAction(reference.id, '删除资料');
  await page.waitForSelector('.ant-modal-confirm-content');
  assert.equal(await page.$eval('.ant-modal-confirm-content', element => element.textContent), '将从共享 Data Bank 删除“' + reference.title + '”。');
  await pressConfirmation('取消');
  await page.waitForSelector('.ant-modal-confirm', { hidden: true });
  assert.equal(writes.some(value => value === 'DELETE /api/library/items/' + reference.id), false, 'Cancelling deletion must retain the selected reference');
  await waitRow(reference.id);
  await chooseRowAction(reference.id, '下载');
  for (let attempt = 0; attempt < 100 && !existsSync(directory + 'reference.txt'); attempt++) await delay(100);
  assert.equal(readFileSync(directory + 'reference.txt', 'utf8'), text);

  await chooseRowAction(otherReference.id, '删除资料');
  await page.waitForSelector('.ant-modal-confirm-content');
  assert.equal(await page.$eval('.ant-modal-confirm-content', element => element.textContent), '将从共享 Data Bank 删除“' + otherReference.title + '”。');
  await pressConfirmation('删除资料');
  await page.waitForSelector(row(otherReference.id), { hidden: true });
  await waitRow(reference.id);
  assert.equal(writes.filter(value => value === 'DELETE /api/library/items/' + otherReference.id).length, 1);
  assert.equal(writes.some(value => value === 'DELETE /api/library/items/' + reference.id), false, 'Deleting a reference must preserve another reference with the same body');

  const [syncNotification] = await Promise.all([
    waitForSuccessNotification('已同步 4 份文档。'),
    press('.library-header-actions', '同步已有资料'),
  ]);
  assert.equal(await page.$('.library-feedback'), null);
  assert.equal(writes.filter(value => value === 'POST /api/library/import').length, 1);
  const syncNotificationDismissed = await page.waitForFunction(notice => !notice.isConnected, { timeout: 8000 }, syncNotification);
  await syncNotificationDismissed.dispose();
  await syncNotification.dispose();

  writeFileSync(directory + 'only-upload.html', '<p>Independent HTML upload</p>');
  await press('.library-header-actions', 'Upload');
  await page.waitForSelector('.library-upload-modal input[type="file"]');
  const upload = await page.$('.library-upload-modal input[type="file"]');
  await upload.uploadFile(directory + 'only-upload.html');
  await page.waitForSelector('.ant-upload-list-item');
  await press('.library-upload-modal', 'Upload');
  await page.waitForSelector('.library-upload-modal .ant-form-item-explain-error', { visible: true });
  assert.equal(await page.$eval('.library-upload-modal .ant-form-item-explain-error', element => element.textContent), '请选择文档类型。');
  assert.equal(await page.$eval('.library-upload-modal input[role="combobox"]', input => input.getAttribute('aria-invalid')), 'true');
  assert.equal(writes.filter(value => value === 'POST /api/library/files').length, 0, 'Missing document type must block the upload request');
  assert.deepEqual(await page.evaluate(() => window.__libraryForms), []);
  await page.screenshot({ path: directory + 'data-bank-upload-validation.png', fullPage: true, waitForFonts: false });
  await chooseDocumentType('业务文档');
  await press('.library-upload-modal', 'Upload');
  await page.waitForFunction(() => document.querySelector('.library-upload-modal wt-button[aria-busy="true"]'));
  assert.equal(await page.$eval('.library-upload-modal input[role="combobox"]', input => input.disabled), true);
  await page.$eval('.library-upload-modal wt-button[aria-busy="true"]', button => button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })));
  assert.equal(writes.filter(value => value === 'POST /api/library/files').length, 1, 'Disabled/loading activation must not submit a second request');
  releaseUploadFailure();
  await page.waitForFunction(() => document.querySelector('.library-upload-modal .ant-select-selection-item')?.textContent === '业务文档'
    && !document.querySelector('.library-upload-modal wt-button[aria-busy="true"]'));
  assert.equal(await page.$$eval('.library-upload-modal .ant-upload-list-item', files => files.length), 1, 'Failure must retain selected files');
  const uploadSuccessMessage = '已将 1 份资料加入 Data Bank。';
  const [standaloneUploadNotification] = await Promise.all([
    waitForSuccessNotification(uploadSuccessMessage),
    press('.library-upload-modal', 'Upload'),
  ]);
  await page.waitForSelector('.library-upload-modal', { hidden: true });
  await waitRow(standaloneUploadId);
  assert.equal(writes.filter(value => value === 'POST /api/library/files').length, 2);
  assert.match(await page.$eval(row(standaloneUploadId), element => element.textContent), /业务文档/);
  assert.equal(await intakeSourceLabel(standaloneUploadId), '手动上传');
  assert.equal(await page.$eval(row(standaloneUploadId) + ' .library-record-uploader', element => element.textContent), actorName);
  assert.equal(await page.$eval(row(standaloneUploadId) + ' .library-record-uploader', element => element.scrollWidth > element.clientWidth), true);
  await page.hover(row(standaloneUploadId) + ' .library-record-uploader');
  await page.waitForFunction(name => [...document.querySelectorAll('.ant-tooltip:not(.ant-tooltip-hidden) .ant-tooltip-inner')]
    .some(tooltip => tooltip.textContent === name), {}, actorName);
  await page.mouse.move(0, 0);
  await page.waitForSelector('.ant-tooltip:not(.ant-tooltip-hidden)', { hidden: true });
  assert.equal(writes.some(value => value.startsWith('POST /api/review-cases')), false, 'Data Bank must open the HTML item directly');
  await press(row(standaloneUploadId), '编辑文档');
  assert.deepEqual(await page.evaluate(() => window.__libraryOpened.at(-1)), [
    '/human-loop/' + encodeURIComponent(standaloneUploadId), '_blank', 'noopener,noreferrer',
  ], 'A newly uploaded standalone HTML must open the owner’s editor');
  await chooseRowAction(standaloneUploadId, '删除资料');
  await page.waitForSelector('.ant-modal-confirm');
  await pressConfirmation('删除资料');
  await page.waitForFunction(message => document.querySelector('.ant-modal-confirm-content')?.textContent.includes(message), {}, standaloneDeleteError);
  await waitRow(standaloneUploadId);
  assert.equal(standaloneDeleteAttempts, 1, 'A rejected deletion must keep the confirmation and the row');

  const failedListAfterDelete = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/library' && response.status() === 503);
  await pressConfirmation('删除资料');
  await failedListAfterDelete;
  assert.equal(standaloneDeleteAttempts, 2);
  await page.waitForSelector('.ant-modal-confirm', { hidden: true });
  await page.waitForFunction(message => document.querySelector('.library-feedback')?.textContent.includes(message), {}, listingAfterDeleteError);
  assert.equal(await page.$(row(standaloneUploadId)), null, 'A completed deletion must remove the row even if the refreshed list is unavailable');
  await waitRow(pdf.id);

  await openIdFilter();
  await page.type(idInput, standaloneUploadId);
  await applyFilter(idDialog, { id: standaloneUploadId });
  await waitForVisibleRows();
  assert.equal(await page.$('.library-feedback'), null, 'The next successful list request must clear the refresh error');
  await openIdFilter();
  await Promise.all([waitForListing(), mousePress(idDialog + ' button', '清除')]);
  await waitRow(pdf.id);

  writeFileSync(directory + sameNameUpload.pdf.filename, '%PDF-1.4\n%%EOF');
  writeFileSync(directory + sameNameUpload.html.filename, uploadedHtml);
  await press('.library-header-actions', 'Upload');
  const batchUpload = await page.waitForSelector('.library-upload-modal input[type="file"]');
  assert.equal(await page.$('.library-upload-modal .ant-select-selection-item'), null, 'Success must clear the previous document type');
  await page.waitForFunction(() => document.querySelectorAll('.library-upload-modal .ant-upload-list-item').length === 0);
  assert.equal(await page.$$eval('.library-upload-modal .ant-upload-list-item', files => files.length), 0, 'Success must clear selected files');
  await batchUpload.uploadFile(directory + sameNameUpload.pdf.filename, directory + sameNameUpload.html.filename);
  await page.waitForFunction(() => document.querySelectorAll('.library-upload-modal .ant-upload-list-item').length === 2);
  await chooseDocumentType('合同协议');
  const [batchUploadNotification] = await Promise.all([
    waitForSuccessNotification('已将 2 份资料加入 Data Bank。', standaloneUploadNotification),
    press('.library-upload-modal', 'Upload'),
  ]);
  await Promise.all([standaloneUploadNotification.dispose(), batchUploadNotification.dispose()]);
  await page.waitForSelector('.library-upload-modal', { hidden: true });
  await waitRow(sameNameUpload.pdf.id);
  await waitRow(sameNameUpload.html.id);
  assert.notEqual(sameNameUpload.pdf.id, sameNameUpload.html.id);
  assert.equal(await fileTypeCell(sameNameUpload.pdf.id), 'PDF');
  assert.equal(await fileTypeCell(sameNameUpload.html.id), 'HTML');
  assert.equal(writes.filter(value => value === 'POST /api/library/files').length, 3);
  for (const file of [sameNameUpload.pdf, sameNameUpload.html]) {
    assert.match(await page.$eval(row(file.id), element => element.textContent), /合同协议/);
    assert.equal(await intakeSourceLabel(file.id), '手动上传');
    assert.equal(await page.$eval(row(file.id) + ' .library-record-uploader', element => element.textContent), actorName);
  }
  assert.ok(materials.find(item => item.id === sameNameUpload.html.id).htmlDocumentId, 'HTML has a document identity immediately after upload');
  const forms = await page.evaluate(() => window.__libraryForms);
  assert.equal(forms.length, 3);
  assert.deepEqual(forms.map(fields => fields.filter(field => field.key === 'document_type').map(field => field.value)), [['business'], ['business'], ['contract']]);
  assert.deepEqual(forms.map(fields => fields.filter(field => field.key === 'files').map(field => field.value.filename)), [
    ['only-upload.html'], ['only-upload.html'], [sameNameUpload.pdf.filename, sameNameUpload.html.filename],
  ]);
  assert.ok(forms.every(fields => fields.every(field => ['document_type', 'files'].includes(field.key))), 'Uploader identity must come from authenticated backend context, never form data');
  assert.deepEqual(errors, []);
  assert.equal(consoleErrors.some(message => message.includes('insertBefore')), false, 'Upload loading and reset must not corrupt WT button DOM');
  assert.deepEqual(unexpected, []);
  assert.equal(requests.some(value => value.includes('/api/citations') || value.includes('/conversation')), false, 'Data Bank must not read, create or rebind conversation materials');
  await page.screenshot({ path: directory + 'data-bank-desktop.png', fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 1900, height: 1000 });
  await page.waitForFunction((actionWidth, nameWidth) => {
    const headers = [...document.querySelectorAll('.ant-table-thead th')];
    const headerWidth = label => headers.find(cell => cell.textContent.trim() === label)?.getBoundingClientRect().width;
    return Math.abs(headerWidth('Action') - actionWidth) < 2 && headerWidth('Title') > nameWidth + 200;
  }, { timeout: 5000 }, actionColumn.width, actionColumn.nameWidth);
  const wideColumns = await measureColumns();
  assert.ok(Math.abs(wideColumns.width - actionColumn.width) < 2, 'The action column must not stretch at 1900px');
  assert.ok(wideColumns.rows.every(width => Math.abs(width - wideColumns.width) < 2), 'Wide-screen action cells must remain aligned');
  assert.ok(wideColumns.nameWidth > actionColumn.nameWidth + 200, 'The material name should receive the extra desktop width');
  await page.screenshot({ path: directory + 'data-bank-wide.png', fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 390, height: 844 });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.screenshot({ path: directory + 'data-bank-mobile.png', fullPage: true, waitForFonts: false });
  const mobileTableLeft = await page.$eval(tableBody, table => {
    table.scrollLeft = table.scrollWidth;
    return table.scrollLeft;
  });
  assert.ok(mobileTableLeft > 0, 'Narrow screens must scroll the columns inside the table');
  await page.waitForFunction(selector => {
    const viewport = document.querySelector(selector);
    const header = viewport.querySelector('.ant-table-thead tr').lastElementChild.getBoundingClientRect();
    const cell = viewport.querySelector('.ant-table-row').lastElementChild.getBoundingClientRect();
    const viewportRight = viewport.getBoundingClientRect().left + viewport.clientWidth;
    return Math.abs(header.right - viewportRight) < 2
      && Math.abs(header.left - cell.left) < 1 && Math.abs(header.right - cell.right) < 1;
  }, { timeout: 5000 }, tableBody);
  await page.screenshot({ path: directory + 'data-bank-mobile-actions.png', fullPage: true, waitForFonts: false });
  await page.setViewport({ width: 1560, height: 1000 });
  await page.$eval(tableBody, table => { table.scrollLeft = 0; });

  await openLibraryReview(sameNameUpload.html);
  const uploadedWorkspace = '/human-loop/' + sameNameUpload.html.id;
  await waitForEditableHtml(uploadedWorkspace, 'Uploaded independent HTML');
  await assertNoPdfAction();
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await waitRow(sameNameUpload.html.id);
  await chooseRowAction(sameNameUpload.pdf.id, '删除资料');
  await pressConfirmation('删除资料');
  await page.waitForSelector(row(sameNameUpload.pdf.id), { hidden: true });
  await waitRow(sameNameUpload.html.id);
  assert.ok(!materials.some(item => item.id === sameNameUpload.pdf.id), 'Deleting a PDF must retain the separately uploaded HTML');

  const beforeOwnerReview = requests.length;
  const legacyWorkspace = '/human-loop/' + originalReviewed.review.id;
  await page.goto(origin + legacyWorkspace, { waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(legacyWorkspace, 'Legacy review HTML');
  assert.equal(await page.$('.library-material-review'), null, 'An owner following a short material link must reach the editor');
  assert.ok(requests.slice(beforeOwnerReview).includes('GET /api/library/items/' + originalReviewed.review.id));
  assert.ok(requests.slice(beforeOwnerReview).includes('GET ' + legacyDocumentPath), 'The owner’s workspace must load the existing private document');
  await assertNoPdfAction();
  await page.waitForFunction(text => document.querySelector('.document-assistant')?.textContent.includes(text), {}, legacyHistory);
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await waitRow(originalReviewed.review.id);

  // Keep the original filter/pagination fixtures stable, then introduce a second owner.
  materials = [memberReviewed.review, memberPdf, memberDuplicatePdf, ...materials];
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitRow(memberReviewed.review.id);
  await waitRow(memberDuplicatePdf.id);
  assert.equal(memberDuplicatePdf.sourceId, pdf.sourceId);
  assert.notEqual(memberDuplicatePdf.id, pdf.id, 'The same content hash under two owners must produce two opaque row IDs');
  assert.ok(await page.$(row(pdf.id)));
  await page.waitForSelector(row(memberReviewed.review.id) + ' wt-button[aria-label="编辑文档"]');
  assert.equal(await page.$eval(moreAction(memberReviewed.review.id), button => button.tabIndex), 0);
  await assertDownloadOnlyMenu(memberReviewed.review.id);
  await assertDownloadOnlyMenu(memberDuplicatePdf.id);
  await chooseRowAction(memberReviewed.review.id, '下载');
  const memberArchiveDownload = directory + 'member-archive.html';
  for (let attempt = 0; attempt < 100 && !existsSync(memberArchiveDownload); attempt++) await delay(100);
  assert.equal(readFileSync(memberArchiveDownload, 'utf8'), memberLegacyHtml);

  async function changeIdentity(nextActorId, role = 'member', documentPermission = 'edit') {
    await waitRow(reference.id);
    actorId = nextActorId;
    actorRole = role;
    actorPermission = documentPermission;
    const listing = page.waitForResponse(response => response.request().method() === 'GET'
      && new URL(response.url()).pathname === '/api/library');
    await page.evaluate(() => window.dispatchEvent(new Event('focus')));
    await listing;
    await waitRow(reference.id);
  }

  await openRename(reference.id);
  await enterRenameTitle('Identity change waiting');
  await page.keyboard.press('Enter');
  await page.waitForFunction(() => document.querySelector('.library-rename-modal wt-button[aria-busy="true"]'));
  indexStatuses.set(html.id, 'failed');
  await changeIdentity(memberActorId, 'member', 'read');
  await page.waitForSelector('.library-rename-modal', { hidden: true });
  releaseLateRename();
  assert.equal(materials.find(item => item.id === reference.id).title, reference.title, 'Changing identity must cancel the pending rename');
  await waitForVisibleRows(...materials.map(item => item.id));
  await waitIndexStatus(html.id, '失败');
  assert.equal(await page.$(row(html.id) + ' .library-index-status button'), null,
    'A reader can see the failed shared index without being able to retry it');
  assert.equal(await moreActionDisabled(memberReviewed.review.id), 'false', 'The new identity must manage its own HTML');
  for (const item of [reference, pdf, html, originalReviewed.review, originalPdf]) {
    assert.ok(await page.$(row(item.id)), 'Changing accounts must retain shared material visibility');
  }
  await assertDownloadOnlyMenu(originalReviewed.review.id);

  const sharedDownloadDirectory = directory + 'shared/';
  mkdirSync(sharedDownloadDirectory, { recursive: true });
  await cdp.send('Page.setDownloadBehavior', { behavior: 'allow', downloadPath: sharedDownloadDirectory });
  async function verifySharedLegacyHtml(review, artifact) {
    const beforeRequests = requests.length;
    const beforeWrites = writes.length;
    await openReadOnlyReview(review);
    const htmlBody = '.library-material-review__content .ProseMirror';
    await page.waitForFunction(selector => document.querySelector(selector)?.textContent.includes('Legacy review HTML'), {}, htmlBody);
    assert.equal(await page.$eval('.document-page__content-title strong', element => element.textContent), review.title);
    assert.equal(await page.$eval(htmlBody, editor => editor.isContentEditable), false);
    assert.equal(await page.$('[contenteditable="true"]'), null);
    assert.equal(await page.$('.library-material-review__content script, .library-material-review__content img[src^="https:"]'), null);
    assert.equal(await page.evaluate(() => Boolean(window.__libraryInjected)), false);
    assert.equal(await page.$eval('.document-assistant .ant-empty-description', element => element.textContent), '这份文档来自其他用户的工作区，您暂无修改权限。');
    assert.equal(await page.$('.document-assistant textarea, .document-assistant input, .document-assistant form'), null, 'The assistant must remain an inert read-only notice');
    assert.equal(await page.$$eval('button, wt-button', buttons => buttons.some(button => /^(Save|保存|保存文档|接受修改)$/.test(button.textContent.trim()))), false);
    assert.ok(requests.slice(beforeRequests).includes('GET /api/library/items/' + review.id), 'A shared editor must read its HTML and version from one Library snapshot');
    assert.ok(!requests.slice(beforeRequests).includes('GET /api/library/items/' + originalReviewed.html.id), 'Reading an HTML review must not request the underlying file separately');
    assert.ok(!requests.slice(beforeRequests).includes('GET /api/library/items/' + originalPdf.id), 'The shared review must not query PDF detail');
    assert.equal(requests.slice(beforeRequests).some(value => /\/api\/(files|review-cases|html-documents|ai-editor|legal|citations)(?:\/|\?|$)/.test(value)), false, 'Shared reviews must not read private case, chat or AI endpoints');
    assert.equal(writes.length, beforeWrites, 'Shared review must be read-only');
    await assertNoPdfAction();
    await page.screenshot({ path: directory + artifact + '-desktop.png', fullPage: true, waitForFonts: false });
    if (artifact === 'data-bank-shared-member') {
      await page.setViewport({ width: 390, height: 844 });
      await page.waitForSelector(htmlBody, { visible: true });
      assert.equal(await page.$('.library-material-review iframe'), null);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      await page.screenshot({ path: directory + artifact + '-mobile.png', fullPage: true, waitForFonts: false });
      await page.setViewport({ width: 1560, height: 1000 });
    }
    await press('.document-page__content-title', '下载资料');
    const downloadName = review.title.endsWith('.html') ? review.title : review.title + '.html';
    for (let attempt = 0; attempt < 100 && !existsSync(sharedDownloadDirectory + downloadName); attempt++) await delay(100);
    assert.equal(readFileSync(sharedDownloadDirectory + downloadName, 'utf8'), legacyHtml, 'Shared HTML downloads must contain the HTML and retain the current title');
    await closeMaterialReview();
  }
  await verifySharedLegacyHtml(materials.find(item => item.id === originalReviewed.review.id), 'data-bank-shared-member');
  const standaloneDocument = standaloneDocuments.find(document => document.itemId === html.id);
  const trustedContent = standaloneDocument.content;
  standaloneDocument.content = sourceHtml;
  try {
    await openReadOnlyReview(html);
    assert.equal(await page.$eval('.document-page__content-title strong', heading => heading.textContent), 'Renamed standalone');
    await page.waitForFunction(() => document.querySelector('.library-material-review__content .ProseMirror')?.textContent.includes('Read-only library content'));
    assert.equal(await page.$eval('.document-assistant .ant-empty-description', element => element.textContent), '这份文档来自其他用户的工作区，您暂无修改权限。');
    assert.equal(await page.$('.library-material-review__content script, .library-material-review__content img[src^="https:"]'), null);
    assert.equal(await page.evaluate(() => Boolean(window.__libraryInjected)), false);
    assert.equal(await page.$eval('.library-material-review__content .ProseMirror', editor => editor.isContentEditable), false);
    await closeMaterialReview();
  } finally {
    standaloneDocument.content = trustedContent;
  }

  writeFileSync(directory + 'member-upload.html', '<p>Member-owned shared upload</p>');
  await press('.library-header-actions', 'Upload');
  const memberUpload = await page.waitForSelector('.library-upload-modal input[type="file"]');
  await memberUpload.uploadFile(directory + 'member-upload.html');
  await chooseDocumentType('研究报告');
  await press('.library-upload-modal', 'Upload');
  await page.waitForSelector('.library-upload-modal', { hidden: true });
  await waitRow(memberUploadId);
  assert.equal(materials.find(item => item.id === memberUploadId).ownerId, memberActorId);
  assert.equal(await moreActionDisabled(memberUploadId), 'false');

  await changeIdentity(originalActorId);
  await waitRow(memberUploadId);
  await assertDownloadOnlyMenu(memberUploadId);
  assert.equal(await moreActionDisabled(originalReviewed.review.id), 'false');
  assert.ok(await page.$(row(pdf.id)));
  assert.ok(await page.$(row(memberDuplicatePdf.id)), 'Identical content under different owners must remain separate after identity changes');

  const reopenedPath = '/human-loop/' + html.id;
  await openLibraryReview(html);
  await waitForEditableHtml(reopenedPath, 'Standalone HTML in Human Loop');
  assert.equal(await page.$eval('.document-page__content-title strong', heading => heading.textContent), 'Renamed standalone');
  assert.ok(await page.$('.document-assistant textarea'));
  await saveHtmlFromEditor(' edited and saved', '/api/html-documents/' + html.htmlDocumentId + '/html');
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await waitRow(html.id);
  await press(row(html.id), '编辑文档');
  assert.deepEqual(await page.evaluate(() => window.__libraryOpened.at(-1)), [reopenedPath, '_blank', 'noopener,noreferrer']);
  await page.goto(origin + reopenedPath, { waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(reopenedPath, 'edited and saved');
  const legacyPrivateWorkspace = '/human-loop/' + originalReviewed.review.htmlDocumentId;
  await page.goto(origin + legacyPrivateWorkspace, { waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(legacyPrivateWorkspace, 'Legacy review HTML');
  await page.waitForFunction(text => document.querySelector('.document-assistant')?.textContent.includes(text), {}, legacyHistory);
  const legacyMaterialWorkspace = '/human-loop/' + originalReviewed.html.id;
  await page.goto(origin + legacyMaterialWorkspace, { waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(legacyMaterialWorkspace, 'Legacy review HTML');
  await page.goto(origin + '/human-loop/material/' + encodeURIComponent(html.id), { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => location.pathname === '/files-center');
  await waitRow(html.id);

  await changeIdentity(adminActorId, 'admin');
  await waitRow(originalReviewed.review.id);
  assert.equal(await moreActionDisabled(originalReviewed.review.id), 'false', 'Administrators must receive management actions on shared materials');
  const reviewBeforeAdminRename = materials.find(item => item.id === originalReviewed.review.id);
  await openRename(originalReviewed.review.id);
  await enterRenameTitle('Admin named shared HTML');
  await page.keyboard.press('Enter');
  await page.waitForSelector('.library-rename-modal', { hidden: true });
  await page.waitForFunction(selector => document.querySelector(selector)?.textContent.includes('Admin named shared HTML'), {}, row(originalReviewed.review.id));
  const reviewAfterAdminRename = materials.find(item => item.id === originalReviewed.review.id);
  assert.deepEqual(reviewAfterAdminRename, { ...reviewBeforeAdminRename, title: 'Admin named shared HTML' });
  const beforeAdminReview = requests.length;
  await openLibraryReview(reviewAfterAdminRename);
  await waitForEditableHtml(legacyWorkspace, 'Legacy review HTML');
  assert.equal(await page.$eval('.document-page__content-title strong', heading => heading.textContent), reviewAfterAdminRename.title);
  await assertNoPdfAction();
  await saveHtmlFromEditor(' legacy edit by admin', '/api/library/items/' + originalReviewed.review.id + '/html');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(legacyWorkspace, 'legacy edit by admin');
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await waitRow(memberUploadId);

  const memberUploadRow = materials.find(item => item.id === memberUploadId);
  await openLibraryReview(memberUploadRow);
  const adminStandalonePath = '/human-loop/' + encodeURIComponent(memberUploadId);
  await waitForEditableHtml(adminStandalonePath, 'Member-owned shared upload');
  await saveHtmlFromEditor(' standalone edit by admin', '/api/library/items/' + memberUploadId + '/html');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(adminStandalonePath, 'standalone edit by admin');
  assert.ok(requests.slice(beforeAdminReview).every(value => !/\/api\/(files|review-cases|html-documents|ai-editor)(?:\/|\?|$)/.test(value)),
    'Admin must never use the original owner’s private files, case or chat endpoints');
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await waitRow(memberUploadId);
  await chooseRowAction(memberDuplicatePdf.id, '删除资料');
  await page.waitForSelector('.ant-modal-confirm-content');
  await pressConfirmation('删除资料');
  await page.waitForSelector(row(memberDuplicatePdf.id), { hidden: true });
  assert.ok(await page.$(row(pdf.id)), 'Administrator deletion must only remove the selected owner’s copy');
  assert.equal(materials.find(item => item.id === pdf.id).ownerId, originalActorId);
  await changeIdentity(memberActorId);
  await waitRow(memberUploadId);
  await press(row(memberUploadId), '编辑文档');
  const memberWorkspace = '/human-loop/' + memberUploadId;
  assert.deepEqual(await page.evaluate(() => window.__libraryOpened.at(-1)), [memberWorkspace, '_blank', 'noopener,noreferrer']);
  await page.goto(origin + memberWorkspace, { waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(memberWorkspace, 'standalone edit by admin');
  assert.ok(await page.$('.document-assistant textarea'), 'Owner must retain access to their assistant');

  const memberLegacyWorkspace = '/human-loop/' + memberReviewed.review.id;
  await page.goto(origin + memberLegacyWorkspace, { waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(memberLegacyWorkspace, 'Member legacy review HTML');
  await page.waitForFunction(text => document.querySelector('.document-assistant')?.textContent.includes(text), {}, memberLegacyHistory);
  await assertNoPdfAction();
  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await press(row(memberReviewed.review.id), '更多操作');
  await page.waitForSelector(actionMenu, { visible: true });
  assert.deepEqual(
    await page.$$eval(rowMenuItems, items => items.map(item => item.textContent.trim())),
    ['重命名', '下载', '删除资料'],
  );
  await mousePress(rowMenuItems, '删除资料');
  await page.waitForSelector('.ant-modal-confirm-content');
  assert.match(await page.$eval('.ant-modal-confirm-content', element => element.textContent), /该文档的聊天记录也会永久删除/);
  const deletedReviewedHtml = page.waitForResponse(response => response.request().method() === 'DELETE'
    && new URL(response.url()).pathname === '/api/library/items/' + memberReviewed.review.id);
  await pressConfirmation('删除资料');
  assert.equal((await deletedReviewedHtml).status(), 204);
  await page.waitForSelector('.ant-modal-confirm', { hidden: true });
  await page.waitForSelector(row(memberReviewed.review.id), { hidden: true });
  await waitRow(memberPdf.id);
  assert.equal(await fileTypeCell(memberPdf.id), 'PDF');
  assert.equal(await page.$(row(memberReviewed.html.id)), null, 'Deleting reviewed HTML must not restore the underlying HTML row');
  const retainedPdfPath = '/api/library/items/' + memberPdf.id + '/download';
  const deletedPaths = [
    '/api/library/items/' + memberReviewed.review.id,
    '/api/library/items/' + memberReviewed.html.id,
    memberDocumentPath, memberHistoryPath, memberHtmlPath,
  ];
  assert.deepEqual(await page.evaluate(async paths => Promise.all(paths.map(async path => (await fetch(path)).status)),
    [...deletedPaths, retainedPdfPath]), [404, 404, 404, 404, 404, 200]);

  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await changeIdentity(originalActorId);
  const versionBeforePdfDelete = versionFor(originalReviewed.review.htmlDocumentId);
  await chooseRowAction(originalPdf.id, '删除资料');
  await page.waitForSelector('.ant-modal-confirm-content');
  assert.match(await page.$eval('.ant-modal-confirm-content', element => element.textContent), /archived\.pdf/);
  const deletedPdf = page.waitForResponse(response => response.request().method() === 'DELETE'
    && new URL(response.url()).pathname === '/api/library/items/' + originalPdf.id);
  await pressConfirmation('删除资料');
  assert.equal((await deletedPdf).status(), 204);
  await page.waitForSelector('.ant-modal-confirm', { hidden: true });
  await page.waitForSelector(row(originalPdf.id), { hidden: true });
  await waitRow(originalReviewed.review.id);
  await page.goto(origin + legacyWorkspace, { waitUntil: 'domcontentloaded' });
  await waitForEditableHtml(legacyWorkspace, 'legacy edit by admin');
  await page.waitForFunction(text => document.querySelector('.document-assistant')?.textContent.includes(text), {}, legacyHistory);
  await assertNoPdfAction();
  assert.equal(versionFor(originalReviewed.review.htmlDocumentId), versionBeforePdfDelete);

  const privateRequests = requests.filter(value => /\/api\/(files|review-cases|html-documents|ai-editor|legal|citations)(?:\/|\?|$)/.test(value));
  const legacyPrivateRequests = [...legacyPrivatePaths.keys()].map(path => 'GET ' + path);
  assert.ok(privateRequests.every(value => standaloneDocuments.some(document => value.includes(document.id) || value.includes(document.fileId))
    || legacyPrivateRequests.includes(value.split('?')[0])), 'Only the owner’s HTML workspaces may call private document APIs');

  await page.goto(origin + '/files-center', { waitUntil: 'domcontentloaded' });
  await waitRow(originalReviewed.review.id);
  scopedAssistantNavigation = true;
  const scopeRead = page.waitForResponse(response => {
    const url = new URL(response.url());
    return response.request().method() === 'GET' && url.pathname === '/api/library'
      && url.searchParams.get('id') === originalReviewed.review.id;
  });
  await press(row(originalReviewed.review.id), '问这份资料');
  await page.waitForFunction(id => location.pathname === '/assistant'
    && location.search === '?' + new URLSearchParams({ libraryItemId: id }), {}, originalReviewed.review.id);
  assert.equal((await scopeRead).status(), 200);
  assert.deepEqual(await page.evaluate(() => window.__libraryOpened), [], 'Opening the scoped Assistant must use the current tab');

  assert.deepEqual(errors, []);
  assert.deepEqual(unexpected, []);
  assert.equal(sourceDigest(), startingSourceDigest, 'The fixture source must not change while its browser run is in progress');
  console.log('PASS: Data Bank shared visibility, admin HTML editing via Human Loop, private owner assistant, scoped shared downloads and read-only reviews, identity cancellation, rename, filters, upload metadata, responsive layout and scoped Assistant navigation.');
  console.log('Artifacts: ' + directory);
} catch (error) {
  if (page) console.error((await page.evaluate(() => document.body.innerText).catch(() => '')).slice(0, 6000));
  console.error(JSON.stringify({ requests, writes, unexpected, errors, consoleErrors }));
  if (page) await page.screenshot({ path: directory + 'data-bank-failure.png', fullPage: true }).catch(() => {});
  throw error;
} finally {
  if (browser) await browser.close();
  await server.close();
}
