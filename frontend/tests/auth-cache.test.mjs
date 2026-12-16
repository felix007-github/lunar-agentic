import assert from 'node:assert/strict';
import { after, afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const originalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
const vite = await createServer({
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true }, root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
const cache = await vite.ssrLoadModule('/src/auth/session-cache.ts');
const values = new Map();
Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: {
  get length() { return values.size; },
  key(index) { return [...values.keys()][index] ?? null; },
  getItem(key) { return values.get(key) ?? null; },
  setItem(key, value) { values.set(key, value); },
  removeItem(key) { values.delete(key); },
} });
afterEach(() => { cache.selectSessionCacheOwner(null); values.clear(); });
after(async () => {
  await vite.close();
  if (originalStorage) Object.defineProperty(globalThis, 'localStorage', originalStorage);
  else delete globalThis.localStorage;
});

test('a confirmed identity never reads the previous account conversation or bookmarks', () => {
  values.set('assistant-conversation', 'legacy-private-chat');
  values.set('assistant-bookmarks:legacy-private-chat', '["private-message"]');
  values.set('platform-sidebar-collapsed', 'true');
  cache.selectSessionCacheOwner('alice');
  assert.equal(values.has('assistant-conversation'), false);
  assert.equal(values.has('assistant-bookmarks:legacy-private-chat'), false);
  const aliceKey = cache.userPreferenceKey('assistant-conversation');
  const aliceBookmarks = cache.userPreferenceKey('assistant-bookmarks:alice-chat');
  values.set(aliceKey, 'alice-private-chat');
  values.set(aliceBookmarks, '["alice-message"]');
  cache.selectSessionCacheOwner('bob');
  assert.notEqual(cache.userPreferenceKey('assistant-conversation'), aliceKey);
  assert.equal(values.has(aliceKey), false);
  assert.equal(values.get(cache.userPreferenceKey('assistant-bookmarks:alice-chat')), undefined);
  cache.selectSessionCacheOwner('alice');
  assert.equal(values.get(cache.userPreferenceKey('assistant-bookmarks:alice-chat')), '["alice-message"]');
  assert.equal(values.get('platform-sidebar-collapsed'), 'true');
});

test('an expired session clears queries while retaining account-scoped bookmark IDs and layout preferences', () => {
  cache.selectSessionCacheOwner('alice');
  values.set(cache.userPreferenceKey('assistant-conversation'), 'alice-private-chat');
  values.set('lunar-user:bob:assistant-bookmarks:bob-chat', '["bob-private-message"]');
  values.set('platform-sidebar-collapsed', 'true');
  cache.selectSessionCacheOwner(null);
  assert.equal(values.has('lunar-user:alice:assistant-conversation'), false);
  assert.equal(values.get('lunar-user:bob:assistant-bookmarks:bob-chat'), '["bob-private-message"]');
  assert.equal(values.get('platform-sidebar-collapsed'), 'true');
  assert.notEqual(cache.userPreferenceKey('assistant-bookmarks:bob-chat'), 'lunar-user:bob:assistant-bookmarks:bob-chat');
});
