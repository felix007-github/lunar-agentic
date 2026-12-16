import assert from "node:assert/strict";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const vite = await createServer({
  resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
  appType: "custom",
  configFile: false,
  logLevel: "error",
  optimizeDeps: { noDiscovery: true },
  root: fileURLToPath(new URL("..", import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
after(() => vite.close());
const { runAssistantRequest } = await vite.ssrLoadModule(
  "/src/services/ai-editor/workflows/run-assistant-request.ts"
);
const { SUMMARY_COMMAND } = await vite.ssrLoadModule(
  "/src/services/ai-editor/workflows/options.ts"
);
const version = { generation: 1, revision: 3 };
const snapshot = (context = {}) => ({
  baseVersion: version,
  context: {
    selection: { kind: "none" },
    ...context,
  },
});

function fixture() {
  const calls = [],
    messages = [],
    previews = [];
  let currentRequest,
    cleared = 0;
  const runtime = {
    editor: {
      async getAiContext() {
        return { ok: true, value: snapshot() };
      },
      async getAiRetrievalCatalog() {
        assert.fail("Unexpected document retrieval");
      },
      async previewAiEditProposal(proposal) {
        previews.push(proposal);
        return { kind: "previewed", preview: { ...proposal, changes: [] } };
      },
    },
    command: "Hello",
    conversationId: "conversation",
    documentId: "document",
    turnId: "turn",
    controller: new AbortController(),
    retrievalIndexKeyRef: { current: undefined },
    transport: {
      async send(request, options) {
        calls.push(request);
        assert.equal(options.turnId, "turn");
        assert.equal(options.signal, runtime.controller.signal);
        return runtime.respond(request);
      },
    },
    retrievalTransport: {
      index() {
        assert.fail("Unexpected index");
      },
      search() {
        assert.fail("Unexpected search");
      },
    },
    activateRequest(id) {
      currentRequest = id;
    },
    isRequestCurrent(id) {
      return id === currentRequest;
    },
    isActive() {
      return !runtime.controller.signal.aborted;
    },
    isMounted() {
      return true;
    },
    onStreamEvent() {},
    showProgress() {},
    startModelProcessing() {},
    clearStream() {},
    setRequestPhase() {},
    withModelElapsedTime: (value) => value,
    clearInstruction() {
      cleared++;
    },
    appendMessage(message) {
      messages.push(message);
    },
    updateContext() {},
    updateBudget() {},
    onPreviewChange() {},
    respond() {
      return { kind: "message", message: "Hello back" };
    },
  };
  return { runtime, calls, messages, previews, cleared: () => cleared };
}

test("direct chat finishes after routing without retrieving or previewing document edits", async () => {
  const f = fixture();
  await runAssistantRequest(f.runtime);
  assert.deepEqual(
    f.calls.map((call) => call.requestMode),
    ["scope-resolution"]
  );
  assert.equal(f.messages[0].text, "Hello back");
  assert.equal(f.cleared(), 1);
  assert.deepEqual(f.previews, []);
});

test("literal retry rebuilds exact anchors with a fresh request id in the same turn", async () => {
  const f = fixture();
  const candidate = {
    candidateId: "c1",
    text: "Beta",
    target: {
      sourceKey: "text-1",
      from: 0,
      to: 4,
      expectedText: "Beta",
    },
  };
  let literalOptions;
  f.runtime.editor.getAiContext = async (options) => {
    if (options.literalReplacement) literalOptions = options;
    return {
      ok: true,
      value: snapshot({
        editCandidates: [candidate],
        editCandidatesTruncated: false,
      }),
    };
  };
  f.runtime.respond = (request) => {
    if (request.requestMode === "scope-resolution")
      return { kind: "scope-resolution", scope: "selection", summary: "Edit" };
    if (!literalOptions)
      return {
        kind: "literal-resolution",
        matchText: "Beta",
        replacementText: "Gamma",
      };
    return {
      kind: "proposal",
      proposal: {
        proposalId: "p1",
        summary: "Replace Beta",
        baseVersion: version,
        operations: [],
      },
    };
  };
  await runAssistantRequest(f.runtime);
  assert.deepEqual(literalOptions.literalReplacement, {
    matchText: "Beta",
    replacementText: "Gamma",
  });
  assert.deepEqual(literalOptions.retrievalBaseVersion, version);
  assert.equal(f.calls.length, 3);
  assert.notEqual(f.calls[1].requestId, f.calls[2].requestId);
  assert.equal(f.calls[1].conversationId, f.calls[2].conversationId);
  assert.equal(f.calls[1].documentId, f.calls[2].documentId);
  assert.equal(f.previews.length, 1);
  assert.equal(f.messages.at(-1).status, "pending");
});

test("chunked summary reduces all parts in reading order despite out-of-order completion", async () => {
  const f = fixture();
  f.runtime.command = SUMMARY_COMMAND;
  f.runtime.editor.getAiRetrievalCatalog = async () => ({
    ok: true,
    value: {
      baseVersion: version,
      chunks: [1, 2].map((index) => ({
        chunkId: `chunk-${index}`,
        tagName: "p",
        text: "x".repeat(60000),
        candidateIds: [`c${index}`],
      })),
    },
  });
  f.runtime.editor.getAiContext = async (options) => ({
    ok: true,
    value: snapshot({
      documentStructure: {
        version: 1,
        truncated: !options.retrievedChunkIds,
        blocks: [
          {
            blockId: "b1",
            kind: "paragraph",
            tagName: "p",
            text: options.retrievedChunkIds?.[0] ?? "Whole document",
          },
        ],
      },
    }),
  });
  let secondStarted;
  const second = new Promise((resolve) => {
    secondStarted = resolve;
  });
  f.runtime.respond = async (request) => {
    if (request.requestMode === "summary-chunk") {
      const index = request.summaryChunk.chunkIndex;
      if (index === 1) await second;
      else secondStarted();
      return {
        kind: "summary-chunk",
        chunkIndex: index,
        totalChunks: 2,
        overview: `Part ${index}`,
        keyPoints: [`Point ${index}`],
      };
    }
    assert.equal(request.requestMode, "summary-reduce");
    assert.deepEqual(
      request.context.documentSummaryParts.map((part) => part.overview),
      ["Part 1", "Part 2"]
    );
    return { kind: "message", message: "Complete summary" };
  };
  await runAssistantRequest(f.runtime);
  assert.deepEqual(
    f.calls.map((call) => call.requestMode),
    ["summary-chunk", "summary-chunk", "summary-reduce"]
  );
  assert.equal(f.messages.at(-1).text, "Complete summary");
});

test("an aborted in-flight edit cannot produce a preview or a completed message", async () => {
  const f = fixture();
  f.runtime.respond = (request) => {
    if (request.requestMode === "scope-resolution")
      return { kind: "scope-resolution", scope: "selection", summary: "Edit" };
    f.runtime.controller.abort();
    return { kind: "proposal", proposal: { proposalId: "late" } };
  };
  await assert.rejects(runAssistantRequest(f.runtime), { name: "AbortError" });
  assert.deepEqual(f.previews, []);
  assert.deepEqual(f.messages, []);
  assert.equal(f.cleared(), 0);
});
