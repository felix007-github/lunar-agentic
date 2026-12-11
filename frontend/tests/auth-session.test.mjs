import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';
import { authenticatedFetch, cancelSessionRequests, SESSION_EXPIRED_EVENT } from '../src/services/authenticated-fetch.mjs';
import { safeReturnPath } from '../src/auth/safe-return.mjs';

const originalFetch = globalThis.fetch;
const originalWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
afterEach(() => {
  cancelSessionRequests();
  globalThis.fetch = originalFetch;
  if (originalWindow) Object.defineProperty(globalThis, 'window', originalWindow);
  else delete globalThis.window;
});

test('login return paths preserve internal document and conversation deep links', () => {
  for (const path of ['/human-loop/document-1?tab=preview#selection', '/assistant?conversation=chat-1', '/files-center']) {
    assert.equal(safeReturnPath(path, 'http://127.0.0.1:5100'), path);
  }
});

test('login return paths reject other origins, alternate slashes and login loops', () => {
  for (const path of [null, '', 'https://outside.test', '//outside.test/path', '/\\outside.test', '/%2foutside.test', '/%5coutside.test', '/login?next=/assistant', '/LOGIN', '/lo%67in', '/login/again', '/path\nnext', '/bad%']) {
    assert.equal(safeReturnPath(path, 'http://127.0.0.1:5100'), '/files-center', String(path));
  }
});

test('protected requests always include cookies and preserve caller cancellation', async () => {
  const owner = new AbortController();
  let sent;
  globalThis.fetch = async (_url, init) => { sent = init; return new Response('{}'); };
  await authenticatedFetch('/api/legal/state', { credentials: 'omit', signal: owner.signal });
  assert.equal(sent.credentials, 'include');
  assert.equal(sent.cache, 'no-store');
  assert.equal(sent.signal.aborted, false);
  owner.abort();
  assert.equal(sent.signal.aborted, true);
});

test('changing identity aborts old requests while new requests have a fresh signal', async () => {
  const caller = new AbortController();
  const signals = [];
  globalThis.fetch = (_url, init) => {
    signals.push(init.signal);
    return new Promise((_resolve, reject) => init.signal.addEventListener('abort', () => reject(new DOMException('Cancelled', 'AbortError')), { once: true }));
  };
  const first = authenticatedFetch('/api/review-cases', { signal: caller.signal });
  const second = authenticatedFetch('/api/legal/state');
  cancelSessionRequests();
  await Promise.all([assert.rejects(first, { name: 'AbortError' }), assert.rejects(second, { name: 'AbortError' })]);
  assert.ok(signals.every(signal => signal.aborted));
  assert.equal(caller.signal.aborted, false);
  globalThis.fetch = async (_url, init) => { assert.equal(init.signal.aborted, false); return new Response('{}'); };
  assert.equal((await authenticatedFetch('/api/legal/state')).status, 200);
});

test('a late response from the previous identity is rejected even if transport ignored abort', async () => {
  let finish;
  globalThis.fetch = () => new Promise(resolve => { finish = resolve; });
  const pending = authenticatedFetch('/api/review-cases');
  cancelSessionRequests();
  finish(new Response('{"private":"previous-account"}'));
  await assert.rejects(pending, { name: 'AbortError' });
});

test('an expired session signals the boundary, while permission failures do not log users out', async () => {
  const browser = new EventTarget();
  Object.defineProperty(globalThis, 'window', { configurable: true, value: browser });
  let expired = 0;
  browser.addEventListener(SESSION_EXPIRED_EVENT, () => { expired += 1; });
  globalThis.fetch = async () => new Response('{}', { status: 403 });
  await authenticatedFetch('/api/auth/users');
  assert.equal(expired, 0);
  globalThis.fetch = async () => new Response('{}', { status: 401 });
  await authenticatedFetch('/api/legal/state');
  assert.equal(expired, 1);
});
