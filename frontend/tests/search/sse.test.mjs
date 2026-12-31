import assert from 'node:assert/strict';
import { after, afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { '@': fileURLToPath(new URL('../../src', import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true },
  root: fileURLToPath(new URL('../..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
const { committedAssistantMessage, streamChat } = await vite.ssrLoadModule('/src/services/search-stream.mjs');
const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });
after(() => vite.close());

function sseResponse(body) {
  return new Response(body, { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } });
}

test('streamChat handles split UTF-8, comments, multiline data and CR/LF/CRLF', async () => {
  const bytes = new TextEncoder().encode(
    ': keepalive\r\nevent: delta\r\ndata: {\r\ndata: "text":"中文🧠"}\r\n\r\n'
    + 'event: stage\rdata: {"text":"整理中"}\r\r'
    + 'event: done\ndata: {"cached":true}\n\n',
  );
  let offset = 0;
  globalThis.fetch = async () => sseResponse(new ReadableStream({
    pull(source) {
      if (offset === bytes.length) source.close();
      else source.enqueue(bytes.slice(offset, ++offset));
    },
  }));
  const events = [];
  let done = 0;

  const result = await streamChat('http://test', {}, (kind, value) => events.push([kind, value]), undefined, () => { done++; });

  assert.deepEqual(events, [['delta', { text: '中文🧠' }], ['stage', { text: '整理中' }]]);
  assert.deepEqual(result, { cached: true });
  assert.equal(done, 1);
});

test('streamChat rejects missing completion, server errors and HTTP errors', async () => {
  globalThis.fetch = async () => sseResponse('event: delta\ndata: {"text":"预览"}\n\n');
  await assert.rejects(() => streamChat('http://test', {}, () => {}), /提前结束/);
  globalThis.fetch = async () => sseResponse('event: error\ndata: {"error":"校验失败"}\n\n');
  await assert.rejects(() => streamChat('http://test', {}, () => {}), /校验失败/);
  globalThis.fetch = async () => Response.json({ error: '请求无效' }, { status: 400 });
  await assert.rejects(() => streamChat('http://test', {}, () => {}), /请求无效/);
});

test('streamChat never accepts a truncated or malformed completion frame', async () => {
  for (const [body, error] of [
    ['event: done\ndata: {"cached":true}\n', /提前结束/],
    ['event: done\r\ndata: {"cached":true}', /提前结束/],
    ['event: done\ndata: {\n\n', SyntaxError],
    ['event: done\ndata: []\n\n', /回复确认格式无效/],
  ]) {
    globalThis.fetch = async () => sseResponse(body);
    await assert.rejects(
      () => streamChat('http://test', {}, () => {}, undefined, () => assert.fail('Incomplete reply was confirmed')),
      error,
    );
  }
});

test('streamChat retains the Assistant event size limit', async () => {
  globalThis.fetch = async () => sseResponse('event: delta\ndata: "' + 'x'.repeat(2_000_000) + '"\n\n');
  await assert.rejects(() => streamChat('http://test', {}, () => {}), /SSE 事件数据过大/);
});

test('streamChat still accepts an older JSON response', async () => {
  const response = { conversation: { id: 'dialogue-1', messages: [] } };
  globalThis.fetch = async () => Response.json(response);
  assert.deepEqual(await streamChat('http://test', {}, () => {}), response);
});

test('route cancellation aborts the in-flight chat request', async () => {
  const controller = new AbortController();
  globalThis.fetch = async (_url, options) => new Promise((_resolve, reject) => {
    options.signal.addEventListener('abort', () => reject(new DOMException('Request aborted', 'AbortError')), { once: true });
  });
  const pending = streamChat('http://test', {}, () => {}, controller.signal);
  controller.abort();
  await assert.rejects(pending, error => error.name === 'AbortError');
});

test('route cancellation releases a stalled chat stream', async () => {
  const controller = new AbortController();
  let signalReading;
  let cancelled = false;
  const reading = new Promise(resolve => { signalReading = resolve; });
  const response = sseResponse(new ReadableStream({
    pull() { signalReading(); },
    cancel() { cancelled = true; },
  }, { highWaterMark: 0 }));
  globalThis.fetch = async () => response;

  const pending = streamChat('http://test', {}, () => {}, controller.signal);
  await reading;
  controller.abort();

  await assert.rejects(pending, error => error.name === 'AbortError');
  assert.equal(cancelled, true);
  assert.equal(response.body.locked, false);
});

test('only a saved assistant message for the current turn can complete the UI directly', () => {
  const requestId = 'turn-current';
  const answer = {
    id: 'assistant:' + requestId, role: 'assistant', requestId, status: 'complete',
    content: '已经校验的回答', sources: [{ id: 'source-1' }],
  };
  assert.deepEqual(committedAssistantMessage({ assistantMessage: answer }, requestId), answer);
  assert.equal(committedAssistantMessage({}, requestId), undefined);
  for (const invalid of [{ id: 'assistant:old' }, { requestId: 'old' }, { role: 'user' }, { status: 'pending' }, { content: null }]) {
    assert.equal(committedAssistantMessage({ assistantMessage: { ...answer, ...invalid } }, requestId), undefined);
  }
});
