import assert from 'node:assert/strict';
import { after, afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { act, createElement } from 'react';
import { TestEnvironment } from 'jest-environment-jsdom';
import { createServer } from 'vite';

const environment = new TestEnvironment({ projectConfig: { testEnvironmentOptions: {}, globals: {} } }, { console });
const browser = environment.global;
const globals = {
  window: browser, document: browser.document, navigator: browser.navigator,
  Event: browser.Event, localStorage: browser.localStorage, IS_REACT_ACT_ENVIRONMENT: true,
};
const originals = new Map(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
for (const [key, value] of Object.entries(globals)) Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
const { createRoot } = await import('react-dom/client');
const vite = await createServer({
  resolve: { alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true }, root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
const { DocumentDraftSession } = await vite.ssrLoadModule('/src/models/document-drafts.ts');
const { useDocument } = await vite.ssrLoadModule('/src/hooks/editor/useDocument.ts');
const { AuthContext } = await vite.ssrLoadModule('/src/auth/AuthContext.ts');
const serve = (await vite.ssrLoadModule('/src/services/http-client.ts')).default;
const { libraryApi } = await vite.ssrLoadModule('/src/services/library-api.ts');
const { cancelSessionRequests } = await vite.ssrLoadModule('/src/services/authenticated-fetch.mjs');
const originalsApi = { get: serve.get, put: serve.put, item: libraryApi.item };
let root, latest;
const alice = { id: 'alice' }, bob = { id: 'bob' };
const result = data => ({ success: true, data });
const snapshot = (html = '<p>Saved</p>', version = 'version-1') => ({
  review_case_id: 'case-a', html, html_version: version, html_filename: 'document.html', pdf_file_id: null,
});
function Probe({ source }) { latest = useDocument(source); return null; }
async function render(user = alice, source = { reviewCaseId: 'case-a' }) {
  if (!root) {
    const container = document.createElement('div');
    document.body.append(container);
    root = createRoot(container);
  }
  await act(async () => root.render(createElement(AuthContext.Provider, { value: { user } }, createElement(Probe, { source }))));
}
function deferred() {
  let resolve;
  const promise = new Promise(yes => { resolve = yes; });
  return { promise, resolve };
}
async function unmount() {
  if (root) await act(async () => root.unmount());
  root = undefined;
}
afterEach(async () => {
  await unmount();
  document.body.replaceChildren();
  localStorage.clear();
  serve.get = originalsApi.get;
  serve.put = originalsApi.put;
  libraryApi.item = originalsApi.item;
});
after(async () => {
  await vite.close();
  await environment.teardown();
  for (const [key, descriptor] of originals) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
});

test('draft identity isolates accounts/documents and malformed entries do not stop recovery', () => {
  const a = new DocumentDraftSession('alice', 'review:a');
  const b = new DocumentDraftSession('bob', 'review:a');
  const other = new DocumentDraftSession('alice', 'review:b');
  a.write('<p>Alice only</p>', 'v1');
  localStorage.setItem(a.prefix + 'broken', '{not-json');
  assert.equal(b.latest(''), undefined);
  assert.equal(other.latest(''), undefined);
  assert.equal(a.latest('').html, '<p>Alice only</p>');
  assert.equal(a.latest('<p>Alice only</p>'), undefined);
});

test('a tab save/discard cannot erase a different tab draft or a changed recovery snapshot', () => {
  const first = new DocumentDraftSession('alice', 'review:a');
  const second = new DocumentDraftSession('alice', 'review:a');
  const old = first.write('<p>Older</p>', 'v1');
  second.write('<p>Other tab</p>', 'v1');
  first.write('<p>Newer</p>', 'v1');
  second.removeExact(old);
  assert.equal(JSON.parse(localStorage.getItem(first.key)).html, '<p>Newer</p>');
  second.clearOwned();
  assert.equal(first.latest('').html, '<p>Newer</p>');
});

test('dirty tracks edits and undo to the canonical baseline; unmount flushes immediately', async () => {
  serve.get = async () => result(snapshot('<p onclick="bad()">Saved</p><script>bad()</script>'));
  await render();
  assert.equal(latest.isDirty, false);
  assert.equal(latest.document.initialHtml, '<p>Saved</p>');
  await act(async () => latest.updateTargetHtml('<p>Edited</p>'));
  assert.equal(latest.isDirty, true);
  await act(async () => latest.updateTargetHtml('<p>Saved</p>'));
  assert.equal(latest.isDirty, false);
  await act(async () => latest.updateTargetHtml('<p>Last keystroke</p>'));
  await unmount();
  assert.equal(new DocumentDraftSession('alice', 'review:case-a').latest('').html, '<p>Last keystroke</p>');
});

test('save sends loaded version and retains edits made while a save is pending', async () => {
  const pending = deferred();
  let request;
  serve.get = async () => result(snapshot());
  serve.put = (path, data) => { request = { path, data }; return pending.promise; };
  await render();
  let saving;
  await act(async () => { saving = latest.saveTargetHtml('<p>Submitted</p>'); });
  await act(async () => latest.updateTargetHtml('<p>Typed during save</p>'));
  await act(async () => { pending.resolve(result(snapshot('<p>Submitted</p>', 'version-2'))); await saving; });
  assert.equal(request.data.expected_version, 'version-1');
  assert.equal(latest.document.version, 'version-2');
  assert.equal(latest.document.targetHtml, '<p>Typed during save</p>');
  assert.equal(latest.isDirty, true);
  const draft = new DocumentDraftSession('alice', 'review:case-a').latest('');
  assert.equal(draft.baseVersion, 'version-2');
  assert.equal(draft.html, '<p>Typed during save</p>');
});

test('a canonical successful save is clean and preserves another tab draft', async () => {
  serve.get = async () => result(snapshot());
  serve.put = async () => result(snapshot('<p>Cleaned</p>', 'version-2'));
  await render();
  const other = new DocumentDraftSession('alice', 'review:case-a');
  other.write('<p>Other tab draft</p>', 'version-1');
  const revision = latest.document.editorRevision;
  await act(async () => latest.saveTargetHtml('<p>Cleaned</p><script>bad()</script>'));
  assert.equal(latest.isDirty, false);
  assert.equal(latest.document.targetHtml, '<p>Cleaned</p>');
  assert.equal(latest.document.editorRevision, revision + 1);
  assert.equal(other.latest('').html, '<p>Other tab draft</p>');
});

test('conflict preserves editor and draft; refresh offers recovery with stale base protection', async () => {
  serve.get = async () => result(snapshot());
  serve.put = async () => ({ success: false, status: 409, message: 'conflict' });
  await render();
  await act(async () => { await assert.rejects(latest.saveTargetHtml('<p>My version</p>'), /其他窗口/); });
  assert.equal(latest.conflict, true);
  assert.equal(latest.document.targetHtml, '<p>My version</p>');
  await unmount();
  serve.get = async () => result(snapshot('<p>Latest server</p>', 'version-2'));
  await render();
  assert.equal(latest.document.targetHtml, '<p>Latest server</p>');
  assert.equal(latest.isDirty, false, 'Recovery requires explicit user action');
  assert.equal(latest.recoveryDraft.html, '<p>My version</p>');
  await act(async () => latest.restoreDraft());
  assert.equal(latest.document.targetHtml, '<p>My version</p>');
  assert.equal(latest.document.version, 'version-1', 'A stale draft must not acquire permission to overwrite version-2');
  assert.equal(latest.conflict, true);
  assert.equal(latest.isDirty, true);
});

test('discard removes only the offered draft and pagehide flushes the newest accepted content', async () => {
  const old = new DocumentDraftSession('alice', 'review:case-a');
  old.write('<p>Recover me</p>', 'version-1');
  serve.get = async () => result(snapshot());
  await render();
  assert.ok(latest.recoveryDraft);
  await act(async () => latest.discardDraft());
  assert.equal(localStorage.getItem(old.key), null);
  await act(async () => latest.updateTargetHtml('<p>New content</p>'));
  await act(async () => window.dispatchEvent(new Event('pagehide')));
  assert.equal(old.latest('').html, '<p>New content</p>');
});

test('switching identities never offers or writes the previous account draft under the new user', async () => {
  serve.get = async () => result(snapshot());
  await render();
  await act(async () => latest.updateTargetHtml('<p>Alice private edit</p>'));
  await render(bob);
  assert.equal(latest.recoveryDraft, undefined);
  assert.equal(latest.isDirty, false);
  assert.equal(new DocumentDraftSession('bob', 'review:case-a').latest(''), undefined);
  assert.equal(new DocumentDraftSession('alice', 'review:case-a').latest('').html, '<p>Alice private edit</p>');
});

test('an expired-session save response cannot erase the retained draft', async () => {
  const pending = deferred();
  serve.get = async () => result(snapshot());
  serve.put = () => pending.promise;
  await render();
  let saving;
  await act(async () => { saving = latest.saveTargetHtml('<p>Unsaved private edit</p>'); });
  cancelSessionRequests();
  await act(async () => {
    pending.resolve(result(snapshot('<p>Unsaved private edit</p>', 'version-2')));
    await assert.rejects(saving, error => error.name === 'AbortError');
  });
  assert.equal(latest.document.version, 'version-1');
  assert.equal(new DocumentDraftSession('alice', 'review:case-a').latest('').html, '<p>Unsaved private edit</p>');
});

test('shared library saves use its own public identity and atomic content/version snapshot', async () => {
  const item = { id: 'public-id', title: 'Shared document', htmlVersion: 'shared-v1', files: [] };
  await render(alice, { libraryReview: { item, content: '<p>Shared</p>' } });
  let body;
  serve.put = async (_path, data) => { body = data; return result({ item: { ...item, htmlVersion: 'shared-v2' }, content: '<p>Changed</p>' }); };
  await act(async () => latest.saveTargetHtml('<p>Changed</p>'));
  assert.equal(body.expected_version, 'shared-v1');
  assert.equal(latest.document.version, 'shared-v2');
  assert.equal(latest.isDirty, false);
});

test('loading latest preserves the recovery offer through cleanup and a second refresh', async () => {
  serve.get = async () => result(snapshot());
  await render();
  await act(async () => latest.updateTargetHtml('<p>Keep after reload</p>'));
  serve.get = async () => result(snapshot('<p>New server</p>', 'version-2'));
  await act(async () => latest.reloadDocument());
  assert.equal(latest.recoveryDraft.html, '<p>Keep after reload</p>');
  await act(async () => latest.flushDraft());
  await unmount();
  await render();
  assert.equal(latest.recoveryDraft.html, '<p>Keep after reload</p>');
  // Editing the newly loaded version must not overwrite the offered snapshot.
  await act(async () => latest.updateTargetHtml('<p>Fresh edit</p>'));
  await act(async () => latest.flushDraft());
  const old = [...Array(localStorage.length)].map((_, i) => JSON.parse(localStorage.getItem(localStorage.key(i))));
  assert.ok(old.some(draft => draft.html === '<p>Keep after reload</p>'));
  assert.ok(old.some(draft => draft.html === '<p>Fresh edit</p>'));
});

test('storage quota failures keep the unsaved edit and display a recoverable warning', async () => {
  serve.get = async () => result(snapshot());
  await render();
  const prototype = Object.getPrototypeOf(localStorage);
  const setItem = prototype.setItem;
  try {
    prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
    await act(async () => latest.updateTargetHtml('<p>Keep in editor</p>'));
    await act(async () => latest.flushDraft());
    assert.match(latest.draftError, /无法保存本地草稿/);
    assert.equal(latest.document.targetHtml, '<p>Keep in editor</p>');
    assert.equal(latest.isDirty, true);
  } finally { prototype.setItem = setItem; }
});

test('a late load from an old identity cannot replace the new account document', async () => {
  const previous = deferred();
  serve.get = () => previous.promise;
  await render();
  serve.get = async () => result(snapshot('<p>Bob document</p>', 'bob-version'));
  await render(bob);
  await act(async () => previous.resolve(result(snapshot('<p>Alice late document</p>', 'alice-version'))));
  assert.equal(latest.document.targetHtml, '<p>Bob document</p>');
  assert.equal(latest.document.version, 'bob-version');
});

test('a save superseded by loading latest cannot clean or change the newly loaded document', async () => {
  const pending = deferred();
  serve.get = async () => result(snapshot());
  serve.put = () => pending.promise;
  await render();
  let saving;
  await act(async () => { saving = latest.saveTargetHtml('<p>Earlier submission</p>'); });
  serve.get = async () => result(snapshot('<p>Latest server</p>', 'latest-version'));
  await act(async () => latest.reloadDocument());
  await act(async () => {
    pending.resolve(result(snapshot('<p>Earlier submission</p>', 'earlier-save-version')));
    await assert.rejects(saving, error => error.name === 'AbortError');
  });
  assert.equal(latest.document.targetHtml, '<p>Latest server</p>');
  assert.equal(latest.document.version, 'latest-version');
  assert.equal(latest.recoveryDraft.html, '<p>Earlier submission</p>');
});

test('loading latest refuses to replace unsaved content when its backup cannot be written', async () => {
  let reads = 0;
  serve.get = async () => { reads += 1; return result(snapshot()); };
  await render();
  await act(async () => latest.updateTargetHtml('<p>Only copy of my edit</p>'));
  const revision = latest.document.editorRevision;
  const prototype = Object.getPrototypeOf(localStorage);
  const setItem = prototype.setItem;
  try {
    prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
    await act(async () => assert.rejects(latest.reloadDocument(), /无法保留本机草稿/));
    assert.equal(reads, 1, 'A failed backup must abort before loading another document snapshot');
    assert.equal(latest.document.targetHtml, '<p>Only copy of my edit</p>');
    assert.equal(latest.document.editorRevision, revision);
    assert.equal(latest.isDirty, true);
    assert.match(latest.draftError, /无法保存本地草稿/);
  } finally { prototype.setItem = setItem; }
});

test('loading latest backs up a newer accepted snapshot arriving during the GET', async () => {
  serve.get = async () => result(snapshot());
  await render();
  await act(async () => latest.updateTargetHtml('<p>Initial local edit</p>'));
  const pending = deferred();
  serve.get = () => pending.promise;
  let reload;
  await act(async () => { reload = latest.reloadDocument(); });
  await act(async () => latest.updateTargetHtml('<p>Latest local edit during GET</p>'));
  await act(async () => { pending.resolve(result(snapshot('<p>Latest remote</p>', 'version-2'))); await reload; });
  assert.equal(latest.document.targetHtml, '<p>Latest remote</p>');
  assert.equal(latest.recoveryDraft.html, '<p>Latest local edit during GET</p>');
});

test('a backup failure after loading begins preserves the newer editor content and mount', async () => {
  serve.get = async () => result(snapshot());
  await render();
  await act(async () => latest.updateTargetHtml('<p>Before GET</p>'));
  const revision = latest.document.editorRevision;
  const pending = deferred();
  serve.get = () => pending.promise;
  let reload;
  await act(async () => { reload = latest.reloadDocument(); });
  await act(async () => latest.updateTargetHtml('<p>Newest unsaved edit</p>'));
  const prototype = Object.getPrototypeOf(localStorage);
  const setItem = prototype.setItem;
  try {
    prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
    await act(async () => {
      pending.resolve(result(snapshot('<p>Latest remote</p>', 'version-2')));
      await assert.rejects(reload, /无法保留本机草稿/);
    });
    assert.equal(latest.document.targetHtml, '<p>Newest unsaved edit</p>');
    assert.equal(latest.document.version, 'version-1');
    assert.equal(latest.document.editorRevision, revision);
  } finally { prototype.setItem = setItem; }
});

test('a conflict after a failed draft write does not claim the local backup succeeded', async () => {
  serve.get = async () => result(snapshot());
  serve.put = async () => ({ success: false, status: 409 });
  await render();
  const prototype = Object.getPrototypeOf(localStorage);
  const setItem = prototype.setItem;
  try {
    prototype.setItem = () => { throw new DOMException('Full', 'QuotaExceededError'); };
    await act(async () => assert.rejects(latest.saveTargetHtml('<p>Only editor copy</p>'), /本机草稿保存失败/));
    assert.equal(latest.document.targetHtml, '<p>Only editor copy</p>');
    assert.equal(latest.conflict, true);
  } finally { prototype.setItem = setItem; }
});

test('a shared snapshot with a version but missing canonical HTML fails closed', async () => {
  await render(alice, { libraryReview: {
    item: { id: 'public-id', title: 'Missing body', htmlVersion: 'shared-v1', files: [] }, content: null,
  } });
  assert.equal(latest.document.status, 'error');
  assert.equal(latest.canSave, false);
  assert.match(latest.document.error, /缺少完整 HTML 正文/);
});
