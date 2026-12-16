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
const { store } = await vite.ssrLoadModule('/src/store/index.ts');
const { fetchFileList } = await vite.ssrLoadModule('/src/store/slices/documents-slice.ts');
const { default: client } = await vite.ssrLoadModule('/src/services/http-client.ts');
const { cancelSessionRequests } = await vite.ssrLoadModule('/src/services/authenticated-fetch.mjs');
const originalAdapter = client.instance.defaults.adapter;
let interceptor;

afterEach(() => {
  if (interceptor !== undefined) client.instance.interceptors.response.eject(interceptor);
  interceptor = undefined;
  client.instance.defaults.adapter = originalAdapter;
  cancelSessionRequests();
  store.dispatch({ type: 'auth/sessionCleared' });
});
after(() => vite.close());

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}
function file(id) {
  return { id, source: 'file', sourceId: id, title: id + '.html', filename: id + '.html',
    fileType: 'text/html', size: 100, canDelete: true,
    createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z' };
}

test('a response already parsed before logout cannot restore old-account files after the store resets', async () => {
  const parsed = deferred(), delivery = deferred();
  let first = true;
  client.instance.defaults.adapter = async config => {
    assert.equal(config.url, '/library', 'Data Bank must load the unified authenticated library');
    return { config, headers: {}, status: 200,
      data: { items: [file(first ? 'alice-private' : 'bob-private')], total: 1,
        page: 1, size: 10, counts: { file: 1, reference: 0 } } };
  };
  interceptor = client.instance.interceptors.response.use(async result => {
    if (first) {
      first = false;
      parsed.resolve();
      await delivery.promise;
    }
    return result;
  });
  const earlier = store.dispatch(fetchFileList({ page: 1, size: 10 }));
  await parsed.promise;
  cancelSessionRequests();
  store.dispatch({ type: 'auth/sessionCleared' });
  await store.dispatch(fetchFileList({ page: 1, size: 10 }));
  delivery.resolve();
  await earlier;
  assert.deepEqual(store.getState().filesCenter.tabledata.map(item => item.id), ['bob-private']);
});

test('a late failure from the previous account cannot stop the new account loading indicator', () => {
  const params = { page: 1, size: 10 };
  store.dispatch(fetchFileList.pending('old-request', params));
  store.dispatch({ type: 'auth/sessionCleared' });
  store.dispatch(fetchFileList.pending('new-request', params));
  store.dispatch(fetchFileList.rejected(new Error('Previous account cancelled'), 'old-request', params));
  assert.equal(store.getState().filesCenter.loading, true);
  store.dispatch(fetchFileList.fulfilled({ items: [file('bob-private')], total: 1 }, 'new-request', params));
  assert.equal(store.getState().filesCenter.loading, false);
  assert.equal(store.getState().filesCenter.total, 1);
});
