import assert from 'node:assert/strict';
import { after, afterEach, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true },
  root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
const { requestSse, readServerSentEvents } = await vite.ssrLoadModule('/src/utils/sse.ts');
const { cancelSessionRequests } = await vite.ssrLoadModule('/src/services/authenticated-fetch.mjs');
const originalFetch = globalThis.fetch;
afterEach(() => { cancelSessionRequests(); globalThis.fetch = originalFetch; });
after(() => vite.close());

async function collect(events) {
  const result = [];
  for await (const event of events) result.push(event);
  return result;
}

test('shared SSE utility supports POST, custom headers, credentials and arbitrary event data', async () => {
  const controller = new AbortController();
  let sentSignal;
  const headers = new Headers({ 'Content-Type': 'text/plain', 'X-Task': 'task-1' });
  globalThis.fetch = async (url, init) => {
    assert.equal(url, '/api/jobs/stream');
    assert.equal(init.method, 'POST');
    assert.equal(init.body, 'start job');
    assert.equal(init.credentials, 'include');
    sentSignal = init.signal;
    assert.equal(sentSignal.aborted, false);
    assert.equal(init.headers.get('Accept'), 'text/event-stream');
    assert.equal(init.headers.get('X-Task'), 'task-1');
    assert.equal(init.headers.get('Content-Type'), 'text/plain');
    return new Response('event: job-status\ndata: finished\n\n', { headers: { 'Content-Type': 'text/event-stream; charset=utf-8' } });
  };
  const { response, events } = await requestSse('/api/jobs/stream', {
    method: 'POST', body: 'start job', headers, signal: controller.signal, credentials: 'include',
  });
  assert.equal(headers.has('Accept'), false, 'Caller headers must not be mutated');
  assert.equal(response.bodyUsed, false, 'Opening the request must not buffer the response');
  assert.deepEqual(await collect(events), [{ event: 'job-status', data: 'finished' }]);
  controller.abort();
  assert.equal(sentSignal.aborted, true, 'Caller cancellation must remain connected');
});

test('shared SSE parser decodes split UTF-8 and CR/LF/CRLF without business-specific JSON parsing', async () => {
  const bytes = new TextEncoder().encode(': heartbeat\r\n\r\nevent: task-update\rdata: 你好😀\r\ndata: second line\n\ndata: plain text\n\n');
  let offset = 0;
  const response = new Response(new ReadableStream({
    pull(source) {
      if (offset === bytes.length) return source.close();
      source.enqueue(bytes.slice(offset, ++offset));
    },
  }));
  assert.deepEqual(await collect(readServerSentEvents(response)), [
    { event: 'task-update', data: '你好😀\nsecond line' },
    { event: 'message', data: 'plain text' },
  ]);
  assert.equal(response.body.locked, false);
});

test('JSON fallback and HTTP errors are left unread for callers to interpret', async () => {
  for (const status of [200, 503]) {
    globalThis.fetch = async () => Response.json({ detail: 'Caller-owned result' }, { status });
    const { response, events } = await requestSse('/api/jobs/stream');
    assert.equal(events, undefined);
    assert.equal(response.status, status);
    assert.equal(response.bodyUsed, false);
    assert.deepEqual(await response.json(), { detail: 'Caller-owned result' });
  }
});

test('breaking iteration cancels and unlocks the HTTP body', async () => {
  let cancelled = false;
  const response = new Response(new ReadableStream({
    start(source) { source.enqueue(new TextEncoder().encode('data: done\n\n')); },
    cancel() { cancelled = true; },
  }), { headers: { 'Content-Type': 'text/event-stream' } });
  globalThis.fetch = async () => response;
  const { events } = await requestSse('/api/jobs/stream');
  for await (const event of events) {
    assert.equal(event.data, 'done');
    break;
  }
  assert.equal(cancelled, true);
  assert.equal(response.body.locked, false);
});

test('Request input preserves headers and aborts a stalled reader using its inherited signal', async () => {
  const controller = new AbortController();
  const input = new Request('https://example.test/jobs/stream', { headers: { 'X-Task': 'task-2' }, signal: controller.signal });
  let ready;
  const started = new Promise((resolve) => { ready = resolve; });
  let cancelled = false;
  const response = new Response(new ReadableStream({
    pull() { ready(); },
    cancel() { cancelled = true; },
  }), { headers: { 'Content-Type': 'text/event-stream' } });
  globalThis.fetch = async (request, init) => {
    assert.equal(request, input);
    assert.equal(init.headers.get('X-Task'), 'task-2');
    assert.equal(init.signal.aborted, false);
    return response;
  };
  const { events } = await requestSse(input);
  const pending = collect(events);
  await started;
  controller.abort();
  await assert.rejects(pending, (error) => error.name === 'AbortError');
  assert.equal(cancelled, true);
  assert.equal(response.body.locked, false);
});

test('changing account cancels a stalled SSE reader without waiting for another network chunk', async () => {
  let ready;
  const started = new Promise(resolve => { ready = resolve; });
  let cancelled = false;
  const response = new Response(new ReadableStream({
    pull() { ready(); },
    cancel() { cancelled = true; },
  }), { headers: { 'Content-Type': 'text/event-stream' } });
  globalThis.fetch = async () => response;
  const { events } = await requestSse('/api/jobs/stream');
  const pending = collect(events);
  await started;
  cancelSessionRequests();
  await assert.rejects(pending, error => error.name === 'AbortError');
  assert.equal(cancelled, true);
  assert.equal(response.body.locked, false);
});

test('network errors propagate without reconnecting or resending the request', async () => {
  let calls = 0;
  const networkError = new TypeError('Failed to fetch');
  globalThis.fetch = async () => { calls++; throw networkError; };
  await assert.rejects(requestSse('/api/jobs/stream', { method: 'POST', body: 'start job' }), (error) => error === networkError);
  assert.equal(calls, 1);
});
