import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { '@': fileURLToPath(new URL('../../src', import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error', esbuild: { jsx: 'automatic' },
  optimizeDeps: { noDiscovery: true }, root: fileURLToPath(new URL('../..', import.meta.url)),
  ssr: { noExternal: ['@mache-hangar/components'] },
  server: { middlewareMode: true, ws: false, watch: null },
});
after(() => vite.close());
const { SearchMessageCard } = await vite.ssrLoadModule('/src/components/chat/SearchMessageCard.tsx');
const { committedAssistantMessage } = await vite.ssrLoadModule('/src/services/search-stream.mjs');
const notice = /资料索引尚未就绪，本次使用词法检索。/;
const requestId = 'turn-1';
const answer = { id: 'assistant:' + requestId, role: 'assistant', status: 'complete', requestId, content: '回答。' };
const render = message => renderToStaticMarkup(createElement(SearchMessageCard, { message, actionsDisabled: false }));

test('completed lexical retrieval shows an index notice for pending and deferred versions', () => {
  for (const fallbackReason of ['vector-index-pending', 'vector-index-deferred']) {
    const saved = { ...answer, retrieval: { mode: 'lexical', fallbackReason } };
    assert.match(render(saved), notice);
    assert.match(render(committedAssistantMessage({ assistantMessage: saved }, requestId)), notice);
  }
});

test('other modes, unrelated fallbacks, user messages and incomplete replies omit the notice', () => {
  const retrieval = { mode: 'lexical', fallbackReason: 'vector-index-pending' };
  for (const changes of [
    { retrieval: undefined },
    { retrieval: { ...retrieval, mode: 'hybrid' } },
    { retrieval: { ...retrieval, fallbackReason: 'vector-index-build-failed' } },
    { retrieval: { ...retrieval, fallbackReason: 'vector-search-timeout' } },
    { status: 'streaming' },
    { role: 'user' },
  ]) {
    assert.doesNotMatch(render({ ...answer, retrieval, ...changes }), notice);
  }
});
