import assert from 'node:assert/strict';
import { after, afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { act, createElement, useContext } from 'react';
import { TestEnvironment } from 'jest-environment-jsdom';
import { createServer } from 'vite';

// Reuse the installed editor test environment without adding a second DOM dependency.
const environment = new TestEnvironment({ projectConfig: { testEnvironmentOptions: {}, globals: {} } }, { console });
const browser = environment.global;
const globals = {
  window: browser, document: browser.document, navigator: browser.navigator,
  Event: browser.Event, CustomEvent: browser.CustomEvent,
  Element: browser.Element, HTMLElement: browser.HTMLElement, ShadowRoot: browser.ShadowRoot,
  getComputedStyle: browser.getComputedStyle.bind(browser),
  localStorage: browser.localStorage, IS_REACT_ACT_ENVIRONMENT: true,
};
const originals = new Map(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]));
for (const [key, value] of Object.entries(globals)) Object.defineProperty(globalThis, key, { configurable: true, writable: true, value });
const originalChannel = Object.getOwnPropertyDescriptor(globalThis, 'BroadcastChannel');
class AccountChannel {
  static current;
  constructor() { AccountChannel.current = this; }
  postMessage() {}
  close() {}
}
Object.defineProperty(globalThis, 'BroadcastChannel', { configurable: true, writable: true, value: AccountChannel });

const { createRoot } = await import('react-dom/client');
const vite = await createServer({
  resolve: { alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error', esbuild: { jsx: 'automatic' },
  optimizeDeps: { noDiscovery: true }, root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
const { AuthProvider } = await vite.ssrLoadModule('/src/auth/AuthProvider.tsx');
const { AuthContext } = await vite.ssrLoadModule('/src/auth/AuthContext.ts');
const { authApi, AuthRequestError } = await vite.ssrLoadModule('/src/auth/auth-api.ts');
const { SESSION_EXPIRED_EVENT } = await vite.ssrLoadModule('/src/services/authenticated-fetch.mjs');
const methods = { ...authApi };
const alice = { id: 'alice', username: 'alice', displayName: 'Alice', role: 'admin', active: true };
const bob = { id: 'bob', username: 'bob', displayName: 'Bob', role: 'member', active: true };
let root, latest;

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}
function Probe() { latest = useContext(AuthContext); return null; }
const openRegistration = async () => ({ setupRequired: false, registrationEnabled: true });
async function mount(user = alice, status = openRegistration) {
  authApi.me = async () => user;
  authApi.status = status;
  const container = document.createElement('div');
  document.body.append(container);
  root = createRoot(container);
  await act(async () => root.render(createElement(AuthProvider, null, createElement(Probe))));
}

afterEach(async () => {
  if (root) await act(async () => root.unmount());
  root = undefined;
  document.body.replaceChildren();
  localStorage.clear();
  Object.assign(authApi, methods);
});
after(async () => {
  await vite.close();
  await environment.teardown();
  for (const [key, descriptor] of originals) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
  }
  if (originalChannel) Object.defineProperty(globalThis, 'BroadcastChannel', originalChannel);
  else delete globalThis.BroadcastChannel;
});

test('only the newest focus validation can select the account identity', async () => {
  await mount();
  const earlier = deferred(), newer = deferred();
  const requests = [earlier, newer];
  authApi.me = () => requests.shift().promise;
  await act(async () => {
    window.dispatchEvent(new Event('focus'));
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await act(async () => { newer.resolve(bob); });
  assert.equal(latest.user.id, bob.id);
  await act(async () => { earlier.resolve(alice); });
  assert.equal(latest.user.id, bob.id, 'An older /me response must not restore the previous account');
});

test('failure to read signup policy never enables signup or blocks existing accounts from signing in', async () => {
  await mount(null, async () => { throw new AuthRequestError(503, 'Registration status unavailable'); });
  assert.equal(latest.phase, 'anonymous');
  assert.equal(latest.registration, null);
  authApi.login = async () => ({ user: bob });
  await act(async () => latest.login({ username: 'bob', password: 'example-only' }));
  assert.equal(latest.user?.id, bob.id);
});

test('an expired session waits for current signup policy instead of opening registration', async () => {
  await mount();
  const policy = deferred();
  authApi.status = () => policy.promise;
  await act(async () => { window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)); });
  assert.equal(latest.phase, 'anonymous');
  assert.equal(latest.registration, null);
  await act(async () => { policy.resolve({ setupRequired: false, registrationEnabled: false }); });
  assert.equal(latest.registration?.registrationEnabled, false);
});

test('background validation does not race a pending logout', async () => {
  await mount();
  const leave = deferred();
  let checks = 0, departing;
  authApi.logout = () => leave.promise;
  authApi.me = async () => { checks += 1; return alice; };
  await act(async () => { departing = latest.logout(); });
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  const checksWhileLeaving = checks;
  await act(async () => { leave.resolve(); await departing; });
  assert.equal(checksWhileLeaving, 0);
  assert.equal(latest.phase, 'anonymous');
  assert.equal(latest.registration?.registrationEnabled, true);
});

test('a new login waits for the old logout cookie response and keeps its identity', async () => {
  await mount();
  const leave = deferred(), writes = [];
  let departing, entering;
  authApi.logout = () => { writes.push('logout'); return leave.promise; };
  authApi.login = async () => { writes.push('login'); return { user: bob }; };
  await act(async () => { departing = latest.logout(); });
  await act(async () => { window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)); });
  await act(async () => { entering = latest.login({ username: 'bob', password: 'example-only' }); });
  const writesBeforeLogoutResponse = [...writes];
  await act(async () => { leave.resolve(); await Promise.all([departing, entering]); });
  assert.deepEqual(writesBeforeLogoutResponse, ['logout'], 'Cookie writes must finish in request order');
  assert.deepEqual(writes, ['logout', 'login']);
  assert.equal(latest.user?.id, bob.id, 'The old logout must not expire a newer login');
});

test('a delayed signed-out broadcast reconciles with the current cookie session', async () => {
  await mount(bob);
  await act(async () => { AccountChannel.current.onmessage({ data: 'signed-out' }); });
  assert.equal(latest.phase, 'authenticated');
  assert.equal(latest.user?.id, bob.id);
});

test('a failed logout preserves the account and allows a later validation', async () => {
  await mount();
  authApi.logout = async () => { throw new AuthRequestError(0, 'Temporary outage'); };
  await act(async () => { await assert.rejects(latest.logout(), /Temporary outage/); });
  assert.equal(latest.user.id, alice.id);
  authApi.me = async () => bob;
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  assert.equal(latest.user.id, bob.id);
});

test('a rejected logout does not block a queued login or show its obsolete error', async () => {
  await mount();
  const leave = deferred();
  let departing, entering;
  authApi.logout = () => leave.promise;
  authApi.login = async () => ({ user: bob });
  await act(async () => { departing = latest.logout(); });
  await act(async () => { window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT)); });
  await act(async () => { entering = latest.login({ username: 'bob', password: 'example-only' }); });
  await act(async () => { leave.reject(new AuthRequestError(0, 'Temporary outage')); await Promise.all([departing, entering]); });
  assert.equal(latest.user.id, bob.id);
});

test('an aborted login does not block the next login attempt', async () => {
  await mount(null);
  const earlier = deferred();
  let first, second;
  authApi.login = ({ username }) => username === 'alice' ? earlier.promise : Promise.resolve({ user: bob });
  await act(async () => { first = latest.login({ username: 'alice', password: 'example-only' }).catch(error => error); });
  await act(async () => { second = latest.login({ username: 'bob', password: 'example-only' }); });
  await act(async () => { earlier.reject(new DOMException('Cancelled', 'AbortError')); await second; });
  assert.equal((await first).name, 'AbortError');
  assert.equal(latest.user.id, bob.id);
});

test('a cross-tab event during login waits for the new cookie before refreshing', async () => {
  await mount(null);
  const login = deferred();
  let entering, checks = 0;
  authApi.login = () => login.promise;
  authApi.me = async () => { checks += 1; return bob; };
  await act(async () => { entering = latest.login({ username: 'bob', password: 'example-only' }); });
  await act(async () => { AccountChannel.current.onmessage({ data: 'signed-out' }); });
  const checksBeforeLoginResponse = checks;
  await act(async () => { login.resolve({ user: bob }); await entering; });
  assert.equal(checksBeforeLoginResponse, 0);
  assert.equal(checks, 1);
  assert.equal(latest.user.id, bob.id);
});
