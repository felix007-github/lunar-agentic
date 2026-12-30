import assert from 'node:assert/strict';
import { getEventListeners } from 'node:events';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { '@': fileURLToPath(new URL('../src', import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true }, root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
const { authApi } = await vite.ssrLoadModule('/src/auth/auth-api.ts');
const { startRiskReminderStream } = await vite.ssrLoadModule('/src/services/risk-reminder-stream.ts');
const { notifyRiskReminders, receiveRiskReminder, subscribeRiskReminders } = await vite.ssrLoadModule('/src/services/risk-reminders.ts');
after(() => vite.close());

function listen(t, overrides) {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const globals = { window: new EventTarget(), BroadcastChannel: undefined, localStorage: undefined, ...overrides };
  const originals = Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
  for (const [key, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, key, { configurable: true, value });
  }
  const received = [];
  const stop = subscribeRiskReminders(change => received.push(change));
  t.after(() => {
    stop();
    for (const [key, descriptor] of originals) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  });
  return { received, stop };
}

test('only committed access changes refresh the current tab and broadcast a data-free signal', async t => {
  const messages = [];
  let channel, closed = false;
  class Channel {
    constructor() { channel = this; }
    postMessage(message) { messages.push(message); }
    close() { closed = true; }
  }
  let status = 403;
  const { received, stop } = listen(t, {
    BroadcastChannel: Channel,
    fetch: async () => Response.json({ user: { id: 'example' } }, { status }),
  });
  await assert.rejects(authApi.updateUser('example', { active: false }), { status: 403 });
  status = 200;
  await authApi.updateUser('example', { displayName: 'Renamed' });
  assert.deepEqual([received, messages], [[], []]);
  for (const update of [{ active: false }, { active: true }, { documentPermission: 'read' }, { role: 'member' }]) {
    await authApi.updateUser('example', update);
  }
  assert.deepEqual(messages, ['access', 'access', 'access', 'access']);
  t.mock.timers.tick(100);
  assert.deepEqual(received, ['access'], 'one snapshot covers a burst of access changes');
  notifyRiskReminders('assignment');
  notifyRiskReminders('resolution');
  assert.deepEqual(messages.slice(4), ['assignment', 'resolution']);
  assert.equal(received.length, 1);
  channel.onmessage({ data: { assigneeId: 'example' } });
  channel.onmessage({ data: 'assignment' });
  t.mock.timers.tick(100);
  assert.deepEqual(received.slice(1), ['assignment']);
  stop();
  assert.equal(closed, true);
});

test('a commit arriving from the stream and the writing tab produces one refresh, without losing the next one', t => {
  let channel;
  class Channel {
    constructor() { channel = this; }
    postMessage() {}
    close() {}
  }
  const { received, stop } = listen(t, { BroadcastChannel: Channel });
  channel.onmessage({ data: 'assignment' });
  t.mock.timers.tick(10);
  receiveRiskReminder('assignment');
  t.mock.timers.tick(100);
  assert.deepEqual(received, ['assignment']);
  receiveRiskReminder('assignment');
  t.mock.timers.tick(100);
  assert.deepEqual(received, ['assignment', 'assignment']);
  receiveRiskReminder('resolution');
  stop();
  t.mock.timers.tick(100);
  assert.deepEqual(received, ['assignment', 'assignment']);
});

test('storage fallback clears its signal, ignores unrelated changes and detaches listeners', t => {
  const writes = [];
  const { received, stop } = listen(t, { localStorage: {
    setItem: (key, value) => writes.push([key, value]),
    removeItem: key => writes.push([key, null]),
  } });
  notifyRiskReminders('access');
  const topic = 'lunar:risk-reminders';
  assert.deepEqual(writes, [[topic, 'access'], [topic, null]]);
  for (const [key, newValue] of [['other', 'access'], [topic, 'unknown'], [topic, 'resolution'], [topic, null]]) {
    window.dispatchEvent(Object.assign(new Event('storage'), { key, newValue }));
  }
  t.mock.timers.tick(100);
  assert.deepEqual(received, ['access', 'resolution']);
  stop();
  assert.equal(getEventListeners(window, 'storage').length, 0);
});

test('blocked storage cannot invalidate a successful update or prevent a local refresh', async t => {
  const result = { user: { id: 'example', active: true } };
  const { received } = listen(t, {
    fetch: async () => Response.json(result),
    localStorage: { setItem() { throw new DOMException('Blocked', 'SecurityError'); } },
  });
  assert.deepEqual(await authApi.updateUser('example', { active: true }), result);
  t.mock.timers.tick(100);
  assert.deepEqual(received, ['access']);
});

test('foreground fallback relays only known invalidations and releases streams on hide and unmount', async t => {
  const messages = [], requests = [];
  const document = Object.assign(new EventTarget(), { hidden: true });
  let validations = 0;
  class Channel {
    postMessage(value) { messages.push(value); }
    close() {}
  }
  const { received } = listen(t, {
    navigator: {}, document, BroadcastChannel: Channel,
    fetch: async (url, options) => {
      requests.push({ url, ...options });
      const body = new ReadableStream({ start(controller) {
        controller.enqueue(new TextEncoder().encode([
          'event: ready\ndata: {}', 'event: change\ndata: access',
          'event: change\ndata: {"id":1}', 'event: ignored\ndata: assignment',
          'event: change\ndata: resolution', '',
        ].join('\n\n')));
      } });
      return new Response(body, { headers: { 'Content-Type': 'text/event-stream' } });
    },
  });
  const stop = startRiskReminderStream(async () => { validations++; });
  try {
    assert.equal(requests.length, 0);
    document.hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    await settle();
    t.mock.timers.tick(100);
    assert.equal(requests.length, 1);
    assert.match(requests[0].url, /\/risks\/reminders\/stream$/);
    assert.equal(requests[0].credentials, 'include');
    assert.equal(requests[0].headers.get('Accept'), 'text/event-stream');
    assert.deepEqual(received, ['assignment', 'access', 'resolution']);
    assert.deepEqual(messages, received);
    assert.equal(validations, 1);
    document.hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    assert.equal(requests[0].signal.aborted, true);
    document.hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    assert.equal(requests.length, 2);
  } finally {
    stop();
    await settle();
  }
  assert.equal(requests[1].signal.aborted, true);
  window.dispatchEvent(new Event('pageshow'));
  assert.equal(requests.length, 2);
});

test('a tab waiting for the shared connection still revalidates access and gives up its place on pagehide', t => {
  const locks = [];
  let channel, validations = 0;
  class Channel {
    constructor() { channel = this; }
    postMessage() { assert.fail('Do not echo notifications from another tab'); }
    close() {}
  }
  listen(t, {
    document: new EventTarget(), BroadcastChannel: Channel,
    navigator: { locks: { request: async (name, { signal }) => { locks.push({ name, signal }); } } },
  });
  const stop = startRiskReminderStream(async () => { validations++; });
  try {
    channel.onmessage({ data: 'access' });
    t.mock.timers.tick(100);
    assert.equal(validations, 1);
    window.dispatchEvent(new Event('pagehide'));
    assert.equal(locks[0].signal.aborted, true);
    window.dispatchEvent(new Event('pageshow'));
    window.dispatchEvent(new Event('pageshow'));
    assert.equal(locks.length, 2);
    assert.equal(locks[0].name, locks[1].name);
  } finally {
    stop();
  }
  assert.equal(locks[1].signal.aborted, true);
  channel.onmessage({ data: 'access' });
  t.mock.timers.tick(100);
  assert.equal(validations, 1);
});

const settle = () => new Promise(resolve => setImmediate(resolve));

test('offline aborts even a stalled stream, online reconnects once without releasing the shared lock', async t => {
  let locks = 0;
  const requests = [];
  const { received } = listen(t, {
    document: new EventTarget(),
    navigator: { onLine: true, locks: { request: async (_name, _options, run) => {
      locks++;
      await run();
    } } },
    fetch: async (_url, { signal }) => {
      requests.push(signal);
      return new Response(new ReadableStream({ start(controller) {
        controller.enqueue(new TextEncoder().encode('event: ready\ndata: {}\n\n'));
      } }), { headers: { 'Content-Type': 'text/event-stream' } });
    },
  });
  const stop = startRiskReminderStream(async () => {});
  try {
    await settle();
    t.mock.timers.tick(100);
    assert.deepEqual(received, ['assignment']);
    navigator.onLine = false;
    window.dispatchEvent(new Event('offline'));
    assert.equal(requests[0].aborted, true);
    await settle();
    t.mock.timers.tick(21_000);
    await settle();
    assert.equal(requests.length, 1);
    navigator.onLine = true;
    window.dispatchEvent(new Event('online'));
    window.dispatchEvent(new Event('online'));
    await settle();
    assert.equal(requests.length, 2, 'no timer must elapse before reconnecting');
    assert.equal(locks, 1);
    t.mock.timers.tick(100);
    assert.deepEqual(received, ['assignment', 'assignment'], 'read the missed changes after ready');
    window.dispatchEvent(new Event('online'));
    t.mock.timers.tick(60_000);
    await settle();
    assert.equal(requests.length, 2, 'no duplicate stream or stale retry');
  } finally {
    stop();
    await settle();
  }
  assert.ok(requests.every(signal => signal.aborted));
  assert.equal(getEventListeners(window, 'offline').length, 0);
  assert.equal(getEventListeners(window, 'online').length, 0);
});

test('a transport outage retries each second for 30 seconds then backs off and stops on pagehide', async t => {
  let requests = 0;
  listen(t, {
    navigator: { onLine: true }, document: new EventTarget(),
    fetch: async () => { requests++; throw new TypeError('Network error'); },
  });
  const stop = startRiskReminderStream(async () => {});
  try {
    await settle();
    for (let seconds = 1; seconds <= 30; seconds++) {
      t.mock.timers.tick(1000);
      await settle();
      assert.equal(requests, 1 + seconds);
    }
    t.mock.timers.tick(1999);
    await settle();
    assert.equal(requests, 31);
    t.mock.timers.tick(1);
    await settle();
    assert.equal(requests, 32);
    window.dispatchEvent(new Event('pagehide'));
    window.dispatchEvent(new Event('online'));
    t.mock.timers.tick(60_000);
    await settle();
    assert.equal(requests, 32);
    assert.equal(getEventListeners(window, 'online').length, 0);
  } finally {
    stop();
  }
});

test('online interrupts HTTP backoff, but cannot restart a forbidden subscription', async t => {
  const statuses = [503, 503, 403];
  listen(t, {
    navigator: { onLine: true }, document: new EventTarget(),
    fetch: async () => new Response(null, { status: statuses.shift() }),
  });
  const stop = startRiskReminderStream(async () => {});
  try {
    await settle();
    t.mock.timers.tick(1000);
    await settle();
    t.mock.timers.tick(1500);
    await settle();
    assert.deepEqual(statuses, [403]);
    window.dispatchEvent(new Event('online'));
    await settle();
    assert.deepEqual(statuses, []);
    assert.equal(getEventListeners(window, 'online').length, 0);
    assert.equal(getEventListeners(window, 'offline').length, 0);
  } finally {
    stop();
  }
});
