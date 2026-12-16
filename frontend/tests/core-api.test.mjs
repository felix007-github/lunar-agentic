import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true }, root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null } });
after(() => vite.close());
const { resolveCoreApiUrl } = await vite.ssrLoadModule('/src/services/documents-base.ts');

test('explicit Core URL overrides the shared API base for embedding', () => {
  assert.equal(resolveCoreApiUrl(' http://127.0.0.1:18100/api/ ', '/api'), 'http://127.0.0.1:18100/api');
  assert.equal(resolveCoreApiUrl('/api/core', '/platform/api'), '/api/core');
});

test('all deployment modes share one API base without separate service ports', () => {
  assert.equal(resolveCoreApiUrl(undefined), '/api');
  assert.equal(resolveCoreApiUrl('  ', '/platform/api/'), '/platform/api');
});

const { resolveApiEndpoint } = await vite.ssrLoadModule('/src/services/api-config.ts');
test('public namespaces and explicit endpoints remain distinct under one API', () => {
  assert.equal(resolveApiEndpoint('/api/', 'legal/chat'), '/api/legal/chat');
  assert.equal(resolveApiEndpoint('/api', 'ai-editor/runs'), '/api/ai-editor/runs');
  assert.equal(resolveApiEndpoint('/api', 'ai-editor/chat'), '/api/ai-editor/chat');
  assert.equal(resolveApiEndpoint('/api', 'ai-editor/chat', ' https://api.example.test/custom '), 'https://api.example.test/custom');
});
