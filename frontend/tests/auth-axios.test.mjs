import assert from 'node:assert/strict';
import { after, afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true }, root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
const { default: client } = await vite.ssrLoadModule('/src/services/http-client.ts');
const session = await vite.ssrLoadModule('/src/services/authenticated-fetch.mjs');
const originalWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
afterEach(() => {
  session.cancelSessionRequests();
  if (originalWindow) Object.defineProperty(globalThis, 'window', originalWindow);
  else delete globalThis.window;
});
after(() => vite.close());

test('save conflicts retain their HTTP status and FastAPI error message', async () => {
  const response = await client.responseError({
    config: { sessionVersion: session.currentSessionVersion() },
    response: { status: 409, data: { detail: 'Document has changed. Reload before saving.' } },
    message: 'Request failed with status code 409',
  });
  assert.equal(response.success, false);
  assert.equal(response.status, 409);
  assert.equal(response.message, 'Document has changed. Reload before saving.');
});

test('a late Axios 401 from the previous account cannot expire the current session', async () => {
  const browser = new EventTarget();
  Object.defineProperty(globalThis, 'window', { configurable: true, value: browser });
  let expired = 0;
  browser.addEventListener(session.SESSION_EXPIRED_EVENT, () => { expired += 1; });
  const previousVersion = session.currentSessionVersion();
  session.cancelSessionRequests();
  const error = version => ({
    config: { sessionVersion: version },
    response: { status: 401, data: { message: 'Session expired' } },
    message: 'Request failed',
  });
  await client.responseError(error(previousVersion));
  assert.equal(expired, 0);
  await client.responseError(error(undefined));
  assert.equal(expired, 0, 'Unknown request ownership must not clear the current account');
  await client.responseError(error(session.currentSessionVersion()));
  assert.equal(expired, 1, 'A rejected current-account request must still expire the session');
});
