import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { configureStore } from '@reduxjs/toolkit';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  optimizeDeps: { noDiscovery: true },
  root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
after(() => vite.close());
const { default: chatReducer, chatActions: actions, selectDocumentChat, selectChatSyncError } =
  await vite.ssrLoadModule('/src/store/slices/chat-slice.ts');
const { loadChatHistory, beginChatTurn, reportChatOutcome, retryChatOutcomes, loadOlderChatMessages } =
  await vite.ssrLoadModule('/src/store/thunks/chat-thunks.ts');
const scope = { documentId: 'document-a', sessionId: 'session-a' };
const message = (id, sequence, status = 'complete') => ({ id, sequence, status,
  role: 'assistant', text: `Message ${id}`, metadata: { turnId: 'turn-1' } });
function setup() {
  const store = configureStore({ reducer: { chat: chatReducer } });
  store.dispatch(actions.sessionOpened(scope));
  return { store, dispatch: store.dispatch, read: (id = scope.documentId) => selectDocumentChat(store.getState(), id) };
}
function deferred() {
  let resolve;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
}

test('history and turn responses enter Redux; local and server IDs merge without duplicates', async () => {
  const { dispatch, read } = setup();
  const original = message('assistant-1', 1);
  const waiting = deferred();
  const load = dispatch(loadChatHistory(scope, { load: () => waiting.promise }));
  assert.equal(read().historyStatus, 'loading');
  waiting.resolve({ messages: [original], hasMore: false });
  await load;
  assert.equal(read().historyStatus, 'loaded');
  assert.deepEqual(read().messages, [original]);
  const user = { ...message('turn-2-user'), role: 'user', status: 'pending' };
  dispatch(actions.messagesReceived({ ...scope, messages: [user] }));
  await dispatch(beginChatTurn(scope, { begin: async (id, turnId, instruction) => {
    assert.equal(id, scope.documentId);
    assert.equal(turnId, 'turn-2');
    assert.equal(instruction, 'Hello');
    return [{ ...user, sequence: 2 }];
  } }, 'turn-2', 'Hello'));
  assert.equal(read().messages.length, 2);
  assert.equal(read().messages[1].sequence, 2);
});

test('late history and turn responses cannot overwrite a remounted document or another document', async () => {
  const { dispatch, read } = setup();
  const waiting = deferred();
  const oldLoad = dispatch(loadChatHistory(scope, { load: () => waiting.promise }));
  const oldBegin = dispatch(beginChatTurn(scope, { begin: async () => (await waiting.promise).messages }, 'old', 'Old'));
  dispatch(actions.sessionClosed(scope));
  const next = { ...scope, sessionId: 'new-session' };
  const other = { documentId: 'document-b', sessionId: 'session-b' };
  dispatch(actions.sessionOpened(next));
  dispatch(actions.sessionOpened(other));
  await dispatch(loadChatHistory(next, { load: async () => ({ messages: [message('new', 2)], hasMore: false }) }));
  waiting.resolve({ messages: [message('old', 1)], hasMore: true });
  await Promise.all([oldLoad, oldBegin]);
  assert.deepEqual(read().messages.map((item) => item.id), ['new']);
  assert.deepEqual(read('document-b').messages, []);
  dispatch(actions.sessionClosed(scope));
  assert.equal(read().sessionId, next.sessionId, 'Old cleanup cannot close the new session');
});

test('SSE fragments only update the active request, and transient state clears on navigation', () => {
  const { dispatch, read } = setup();
  dispatch(actions.requestUpdated({ ...scope, patch: { busy: true, requestId: 'request-1', phase: 'reply' } }));
  dispatch(actions.streamDeltaReceived({ ...scope, requestId: 'request-1', delta: 'Hello' }));
  dispatch(actions.streamDeltaReceived({ ...scope, requestId: 'outdated', delta: 'ignored' }));
  dispatch(actions.streamDeltaReceived({ ...scope, sessionId: 'outdated', requestId: 'request-1', delta: 'ignored' }));
  dispatch(actions.streamDeltaReceived({ ...scope, requestId: 'request-1', delta: '😀' }));
  assert.equal(read().request.text, 'Hello😀');
  assert.deepEqual(read().messages, [], 'Partial replies do not become history');
  dispatch(actions.progressReceived({ ...scope, step: { id: 'server-response', label: 'Generating' } }));
  dispatch(actions.progressReceived({ ...scope, step: { id: 'server-response', label: 'Finishing' } }));
  assert.equal(read().request.progress.length, 1);
  assert.equal(read().request.progress[0].label, 'Finishing');
  dispatch(actions.requestUpdated({ ...scope, patch: { busy: false, text: '' } }));
  dispatch(actions.streamDeltaReceived({ ...scope, requestId: 'request-1', delta: 'after-stop' }));
  assert.equal(read().request.text, '');
  dispatch(actions.sessionClosed(scope));
  assert.deepEqual(read().request, { busy: false, text: '', progress: [], elapsedSeconds: 0 });
});

test('paginated history prepends once without replacing a newer local status', async () => {
  const { dispatch, read } = setup();
  await dispatch(loadChatHistory(scope, { load: async () => ({ messages: [message('last', 3, 'accepted')], hasMore: true }) }));
  const waiting = deferred();
  let calls = 0;
  const api = { load: async (id, options) => {
    calls++;
    assert.equal(options.before, 3);
    return waiting.promise;
  } };
  const first = dispatch(loadOlderChatMessages(scope, api));
  await dispatch(loadOlderChatMessages(scope, api));
  assert.equal(calls, 1);
  waiting.resolve({ messages: [message('first', 1), message('last', 3, 'pending')], hasMore: false });
  await first;
  assert.deepEqual(read().messages.map((item) => item.id), ['first', 'last']);
  assert.equal(read().messages[1].status, 'accepted');
  assert.equal(read().olderRequestId, undefined);
  assert.equal(read().hasMore, false);
});

test('failed outcome sync remains retryable after switching documents without replaying edits', async () => {
  const { store, dispatch, read } = setup();
  const accepted = message('turn-1-assistant', 2, 'accepted');
  dispatch(actions.messagesReceived({ ...scope, messages: [accepted] }));
  const outcome = { outcome: 'accepted', proposalId: 'proposal-1' };
  await dispatch(reportChatOutcome(scope.documentId, { report: async () => { throw new Error('offline'); } }, 'turn-1', outcome));
  assert.ok(selectChatSyncError(store.getState(), scope.documentId));
  dispatch(actions.sessionClosed(scope));
  const next = { ...scope, sessionId: 'returned' };
  dispatch(actions.sessionOpened(next));
  await dispatch(loadChatHistory(next, { load: async () => ({ messages: [message(accepted.id, 2, 'pending')], hasMore: false }) }));
  assert.equal(read().messages[0].status, 'accepted', 'Pending sync must not roll accepted status back');
  const calls = [];
  await dispatch(retryChatOutcomes(scope.documentId, { report: async (...args) => {
    calls.push(args);
    return [accepted, message('turn-1-outcome', 3)];
  } }));
  assert.deepEqual(calls, [[scope.documentId, 'turn-1', outcome]]);
  assert.equal(read().messages.length, 2);
  assert.deepEqual(read().pendingOutcomes, {});
  assert.equal(selectChatSyncError(store.getState(), scope.documentId), '');
});

test('out-of-order outcome responses cannot replace the latest sync result', async () => {
  const { dispatch, read } = setup();
  const waiting = deferred();
  const stale = dispatch(reportChatOutcome(scope.documentId, { report: () => waiting.promise }, 'turn-1', { outcome: 'stopped' }));
  await dispatch(reportChatOutcome(scope.documentId, { report: async () => [message('reply', 1, 'error')] },
    'turn-1', { outcome: 'error', message: 'Failed' }));
  waiting.resolve([message('reply', 1, 'stopped')]);
  await stale;
  assert.equal(read().messages[0].status, 'error');
  assert.deepEqual(read().pendingOutcomes, {});
});

test('a history snapshot captured before outcome sync cannot undo the acknowledged update', async () => {
  const { dispatch, read } = setup();
  const waiting = deferred();
  const load = dispatch(loadChatHistory(scope, { load: () => waiting.promise }));
  await dispatch(reportChatOutcome(scope.documentId, { report: async () => [message('reply', 1, 'rejected')] },
    'turn-1', { outcome: 'rejected', proposalId: 'proposal-1' }));
  waiting.resolve({ messages: [message('reply', 1, 'pending')], hasMore: false });
  await load;
  assert.equal(read().messages[0].status, 'rejected');
});

test('history errors can retry and cancelled requests cannot insert their response', async () => {
  const { dispatch, read } = setup();
  await dispatch(loadChatHistory(scope, { load: async () => { throw new Error('Offline'); } }));
  assert.equal(read().historyStatus, 'error');
  assert.equal(read().loadError, 'Offline');
  const controller = new AbortController();
  const waiting = deferred();
  const load = dispatch(loadChatHistory(scope, { load: () => waiting.promise }, controller.signal));
  controller.abort();
  waiting.resolve({ messages: [message('cancelled', 1)], hasMore: false });
  await load;
  assert.equal(read().historyStatus, 'idle');
  assert.deepEqual(read().messages, []);
  await dispatch(loadChatHistory(scope, { load: async () => ({ messages: [message('success', 1)], hasMore: false }) }));
  assert.equal(read().historyStatus, 'loaded');
  assert.equal(read().loadError, '');
});

test('state contains only plain serializable values, not clients, promises, Maps or controllers', async () => {
  const { store, dispatch } = setup();
  await dispatch(reportChatOutcome(scope.documentId, { report: async () => { throw new Error('offline'); } }, 'turn-1', { outcome: 'stopped' }));
  function check(value) {
    if (value === null || value === undefined || ['string', 'number', 'boolean'].includes(typeof value)) return;
    assert.ok(Array.isArray(value) || Object.getPrototypeOf(value) === Object.prototype);
    Object.values(value).forEach(check);
  }
  check(store.getState());
  assert.equal(JSON.parse(JSON.stringify(store.getState())).chat.documents[scope.documentId].pendingOutcomes['turn-1'].status, 'failed');
});

test('a begun pending turn exposes its canonical run before an assistant result exists', async () => {
  const { dispatch, read } = setup();
  const pending = { id: 'turn-1-user', role: 'user', text: 'Summarize', status: 'pending',
    metadata: { turnId: 'turn-1', runId: 'studio-run-1' } };
  const runId = await dispatch(beginChatTurn(scope, { begin: async () => [pending] }, 'turn-1', 'Summarize'));
  assert.equal(runId, 'studio-run-1');
  assert.equal(read().messages[0].status, 'pending');
  assert.equal(read().messages[0].metadata.runId, 'studio-run-1');
});
