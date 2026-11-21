import assert from "node:assert/strict";
import { after, afterEach, describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const vite = await createServer({
  appType: "custom",
  configFile: false,
  logLevel: "error",
  optimizeDeps: { noDiscovery: true },
  root: fileURLToPath(new URL("..", import.meta.url)),
  server: { middlewareMode: true, ws: false },
  ssr: { noExternal: ["@mache-hangar/lunar-editor-core"] },
});
const {
  AiEditTransportError,
  AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS,
  AI_SUMMARY_MAP_CONCURRENCY,
  createBoundedAiConversation,
  createAiEditRequest,
  createAiSummaryChunkGroups,
  getAiSummaryChunkPromptCharacters,
  mapAiSummaryChunksWithConcurrency,
  createHttpAiEditTransport,
  parseAiEditTransportResponse,
  splitAiSummaryChunkGroup,
} = await vite.ssrLoadModule("/src/modules/studio/components/Assistant/ai/transport.ts");
const { createConfiguredAiEditTransport } = await vite.ssrLoadModule(
  "/src/modules/studio/components/Assistant/ai/config.ts",
);
const { parseMathContent } = await vite.ssrLoadModule(
  "/src/modules/studio/components/Assistant/content/math-content.ts",
);
const {
  createHttpAiRetrievalTransport,
  selectAiRetrievalContextHits,
} = await vite.ssrLoadModule(
  "/src/modules/studio/components/Assistant/ai/retrieval.ts",
);
const { advanceAiRequestProgress } = await vite.ssrLoadModule(
  "/src/modules/studio/components/Assistant/chat/ai-request-progress.ts",
);
const { createHttpChatHistoryStore, readChatMessage } =
  await vite.ssrLoadModule("/src/modules/studio/components/Assistant/chat/chat-history.ts");
const { studioRunUrl } = await vite.ssrLoadModule("/src/modules/studio/components/Assistant/chat/chat-run.ts");
const originalFetch = globalThis.fetch;

describe("Document chat history transport", () => {
  const savedMessage = {
    id: "m-1", review_case_id: "doc-1", role: "assistant", content: "Saved answer",
    status: "complete", sequence: 1, metadata_json: {
      exchange: { instruction: "Hello", response: "Saved answer", outcome: "message" },
      exchangeTruncated: true,
      proposal: { operations: ["must never be restored"] },
    },
  };

  it("loads display history through AI Service without restoring client-managed model history", async () => {
    globalThis.fetch = async (url) => {
      assert.equal(url, "http://ai.test/api/ai-editor/documents/doc-1/messages?before=5");
      return Response.json({ items: [savedMessage], has_more: false });
    };
    const page = await createHttpChatHistoryStore("http://ai.test/api/ai-editor/chat").load("doc-1", { before: 5 });
    assert.equal(page.messages[0].text, "Saved answer");
    assert.equal(page.messages[0].metadata.exchange, undefined);
    assert.equal(page.messages[0].metadata.proposal, undefined);
    assert.throws(() => readChatMessage(savedMessage, "another-document"), /格式无效/);
  });

  it("starts a stable turn by sending only the user instruction to AI Service", async () => {
    const store = createHttpChatHistoryStore("http://ai.test/api/ai-editor/chat");
    globalThis.fetch = async (url, options) => {
      assert.equal(url, "http://ai.test/api/ai-editor/documents/doc-1/turns/turn-1");
      assert.equal(options.method, "PUT");
      assert.deepEqual(JSON.parse(options.body), { instruction: "Hello" });
      return Response.json({ items: [] });
    };
    await store.begin("doc-1", "turn-1", "Hello");
    assert.equal(store.save, undefined, "There must be no frontend API for saving assistant content");
  });

  it("keeps canonical run identities in history and binds the begin envelope without inventing legacy IDs", async () => {
    const historical = readChatMessage({ ...savedMessage, status: "obsolete",
      metadata_json: { turnId: "turn-1", runId: "studio-run-1" } }, "doc-1");
    assert.equal(historical.status, "obsolete");
    assert.equal(historical.metadata.runId, "studio-run-1");
    assert.equal(readChatMessage(savedMessage, "doc-1").metadata.runId, undefined);
    globalThis.fetch = async () => Response.json({ runId: "studio-run-1", items: [savedMessage] });
    const messages = await createHttpChatHistoryStore("http://ai.test/api/ai-editor/chat").begin("doc-1", "turn-1", "Hello");
    assert.deepEqual(messages[0].metadata, { turnId: "turn-1", runId: "studio-run-1" });
    const link = new URL(studioRunUrl("run/with?reserved&characters"), "http://studio.test");
    assert.equal(link.pathname, "/flows");
    assert.equal(link.searchParams.get("view"), "runs");
    assert.equal(link.searchParams.get("application"), "studio");
    assert.equal(link.searchParams.get("task"), "run/with?reserved&characters");
  });

  it("reports an obsolete preview through the existing outcome endpoint without claiming rejection", async () => {
    globalThis.fetch = async (url, options) => {
      assert.match(url, /\/turns\/turn-1\/outcome$/);
      assert.deepEqual(JSON.parse(options.body), { outcome: "obsolete", proposalId: "proposal-1", reason: "Version changed" });
      assert.equal(options.keepalive, true);
      return Response.json({ items: [{ ...savedMessage, status: "obsolete", metadata_json: { runId: "studio-run-1" } }] });
    };
    const messages = await createHttpChatHistoryStore("http://ai.test/api/ai-editor/chat").report("doc-1", "turn-1",
      { outcome: "obsolete", proposalId: "proposal-1", reason: "Version changed" });
    assert.equal(messages[0].status, "obsolete");
    assert.equal(messages[0].metadata.runId, "studio-run-1");
  });

  it("reports only an editor outcome with the corresponding proposal ID", async () => {
    const store = createHttpChatHistoryStore("http://ai.test/api/ai-editor/chat");
    globalThis.fetch = async (url, options) => {
      assert.equal(url, "http://ai.test/api/ai-editor/documents/doc-1/turns/turn-1/outcome");
      assert.equal(options.method, "POST");
      assert.deepEqual(JSON.parse(options.body), { outcome: "accepted", proposalId: "p-1" });
      return Response.json({ items: [savedMessage] });
    };
    assert.equal((await store.report("doc-1", "turn-1", { outcome: "accepted", proposalId: "p-1" }))[0].text, "Saved answer");
  });

  it("reports load and save failures instead of silently returning empty history", async () => {
    globalThis.fetch = async () => Response.json({ error: { message: "Storage unavailable" } }, { status: 503 });
    const store = createHttpChatHistoryStore("http://ai.test/api/ai-editor/chat");
    await assert.rejects(store.load("doc-1"), /Storage unavailable/);
    await assert.rejects(store.begin("doc-1", "turn-1", "Hello"), /Storage unavailable/);
  });
});

function streamResponse(content, fragmentSize = 1) {
  const bytes = new TextEncoder().encode(content);
  let offset = 0;
  return new Response(new ReadableStream({
    pull(controller) {
      if (offset === bytes.length) return controller.close();
      controller.enqueue(bytes.slice(offset, offset + fragmentSize));
      offset = Math.min(bytes.length, offset + fragmentSize);
    },
  }), { headers: { "Content-Type": "text/event-stream; charset=utf-8" } });
}

function sseEvent(type, payload) {
  return `event: ${type}\ndata: ${JSON.stringify(payload)}\n\n`;
}

describe("AI editor SSE transport", () => {
  function request() {
    return createAiEditRequest(createSnapshot(), {
      conversationId: "conversation-1", documentId: "document-1",
      instruction: "Hello", requestId: "stream-request",
    });
  }
  function result(activeRequest) {
    return {
      kind: "message", protocolVersion: activeRequest.protocolVersion,
      offsetUnit: activeRequest.offsetUnit, requestId: activeRequest.requestId, message: "你好😀",
    };
  }

  it("binds an optional server run header before streaming events and supports old servers without it", async () => {
    const activeRequest = request(), events = [];
    globalThis.fetch = async () => {
      const response = streamResponse(sseEvent("message-delta", { requestId: activeRequest.requestId, delta: "Hi" }) + sseEvent("result", result(activeRequest)));
      response.headers.set("X-Agent-Run-Id", "studio-run-1");
      return response;
    };
    await createHttpAiEditTransport("https://ai.test/chat").send(activeRequest, {
      onRun: (id) => events.push(id), onEvent: () => events.push("delta"),
    });
    assert.deepEqual(events, ["studio-run-1", "delta"]);
    globalThis.fetch = async () => Response.json(result(activeRequest));
    let runCalls = 0;
    await createHttpAiEditTransport("https://ai.test/chat").send(activeRequest, { onRun: () => runCalls++ });
    assert.equal(runCalls, 0);
  });

  it("negotiates SSE and decodes split UTF-8, CRLF, comments and multiline data", async () => {
    const activeRequest = request();
    const events = [];
    globalThis.fetch = async (_url, init) => {
      assert.equal(init.method, "POST");
      assert.equal(new Headers(init.headers).get("Accept"), "text/event-stream");
      assert.equal(new Headers(init.headers).get("X-Chat-Turn-Id"), "turn-1");
      assert.deepEqual(JSON.parse(init.body), activeRequest);
      return streamResponse([
        ": keep-alive\r\n\r\n",
        'event: progress\r\ndata: {"requestId":"stream-request",\r\ndata: "stage":"generating","message":"生成中"}\r\n\r\n',
        sseEvent("message-delta", { requestId: activeRequest.requestId, delta: "你好😀" }),
        sseEvent("result", result(activeRequest)),
      ].join(""));
    };
    const response = await createHttpAiEditTransport("https://ai.test/chat").send(activeRequest, {
      turnId: "turn-1", onEvent: (event) => events.push(event),
    });
    assert.deepEqual(response, result(activeRequest));
    assert.deepEqual(events.map((event) => event.type), ["progress", "message-delta"]);
    assert.equal(events[1].delta, "你好😀");
  });

  it("delivers deltas while waiting for the result and cancels the reader at completion", async () => {
    const activeRequest = request();
    let source;
    let cancelled = false;
    let received;
    const partial = new Promise((resolve) => { received = resolve; });
    globalThis.fetch = async () => new Response(new ReadableStream({
      start(controller) { source = controller; },
      cancel() { cancelled = true; },
    }), { headers: { "Content-Type": "text/event-stream" } });
    const pending = createHttpAiEditTransport("https://ai.test/chat").send(activeRequest, {
      onEvent: received,
    });
    source.enqueue(new TextEncoder().encode(sseEvent("message-delta", {
      requestId: activeRequest.requestId, delta: "你好",
    })));
    assert.equal((await partial).delta, "你好");
    source.enqueue(new TextEncoder().encode(sseEvent("result", result(activeRequest))));
    assert.deepEqual(await pending, result(activeRequest));
    assert.equal(cancelled, true);
  });

  it("rejects a stream that closes without a complete result and never retries automatically", async () => {
    let calls = 0;
    globalThis.fetch = async () => {
      calls++;
      return streamResponse(sseEvent("message-delta", { requestId: "stream-request", delta: "partial" }));
    };
    await assert.rejects(createHttpAiEditTransport("https://ai.test/chat").send(request()), /未收到完整结果/);
    assert.equal(calls, 1);
  });

  it("rejects mismatched event IDs, malformed data and service error events", async () => {
    for (const [body, pattern] of [
      [sseEvent("message-delta", { requestId: "wrong", delta: "hi" }), /当前请求不匹配/],
      ['event: result\ndata: not-json\n\n', /JSON|Unexpected/],
      [sseEvent("error", { requestId: "stream-request", error: { message: "Gateway failed" } }), /Gateway failed/],
      [sseEvent("result", { requestId: "stream-request", kind: "message" }), /协议|protocol|返回|响应/],
    ]) {
      globalThis.fetch = async () => streamResponse(body);
      await assert.rejects(createHttpAiEditTransport("https://ai.test/chat").send(request()), pattern);
    }
  });

  it("aborts a stalled reader without waiting for another network chunk", async () => {
    const controller = new AbortController();
    let cancelled = false;
    let ready;
    const started = new Promise((resolve) => { ready = resolve; });
    globalThis.fetch = async () => new Response(new ReadableStream({
      start(source) {
        source.enqueue(new TextEncoder().encode(sseEvent("message-delta", {
          requestId: "stream-request", delta: "partial",
        })));
      },
      cancel() { cancelled = true; },
    }), { headers: { "Content-Type": "text/event-stream" } });
    const pending = createHttpAiEditTransport("https://ai.test/chat").send(request(), {
      signal: controller.signal, onEvent: ready,
    });
    await started;
    controller.abort();
    await assert.rejects(pending, (error) => error.name === "AbortError");
    assert.equal(cancelled, true);
  });

  it("does not accept a buffered result after cancellation in a delta callback", async () => {
    const activeRequest = request();
    const controller = new AbortController();
    const body = sseEvent("message-delta", { requestId: activeRequest.requestId, delta: "hi" }) +
      sseEvent("result", result(activeRequest));
    globalThis.fetch = async () => streamResponse(body, 16_384);
    await assert.rejects(createHttpAiEditTransport("https://ai.test/chat").send(activeRequest, {
      signal: controller.signal, onEvent: () => controller.abort(),
    }), (error) => error.name === "AbortError");
  });
});

after(async () => {
  await vite.close();
});

afterEach(() => {
  globalThis.fetch = originalFetch;
});

function createSnapshot() {
  return {
    baseVersion: { generation: 3, revision: 12 },
    context: {
      selection: {
        kind: "text",
        range: {
          sourceKey: "text-1",
          from: 6,
          to: 10,
          expectedText: "Beta",
        },
      },
      focusNode: {
        sourceKey: "paragraph-1",
        kind: "element",
        tagName: "p",
      },
    },
  };
}

describe("AI editor frontend transport", () => {
  it("keeps a bounded retrieval context while preserving strong hits", () => {
    const hits = Array.from({ length: 30 }, (_, index) => ({
      chunkId: `chunk-${index + 1}`,
      rank: index + 1,
      score: index < 2 ? 0.032 - index * 0.001 : 0.016 - index * 0.0001,
    }));

    assert.deepEqual(
      selectAiRetrievalContextHits(hits).map((hit) => hit.chunkId),
      ["chunk-1", "chunk-2", "chunk-3", "chunk-4"],
    );
    assert.equal(
      selectAiRetrievalContextHits(hits.map((hit) => ({
        ...hit,
        score: 0.02 - hit.rank * 0.0002,
      }))).length,
      12,
    );
  });

  it("keeps request progress ordered and replaces a repeated active stage", () => {
    const reading = {
      id: "read-context",
      label: "Reading context",
    };
    const searching = {
      id: "search-document",
      label: "Searching",
      detail: "Index ready",
    };
    const steps = advanceAiRequestProgress(
      advanceAiRequestProgress([], reading),
      searching,
    );

    assert.deepEqual(steps, [reading, searching]);
    assert.deepEqual(
      advanceAiRequestProgress(steps, {
        ...searching,
        detail: "10 hits",
        completedItems: 3,
        totalItems: 10,
      }),
      [
        reading,
        {
          ...searching,
          detail: "10 hits",
          completedItems: 3,
          totalItems: 10,
        },
      ],
    );
  });

  it("uploads a retrieval catalog in bounded batches before commit", async () => {
    const requests = [];
    globalThis.fetch = async (input, init) => {
      const url = String(input);
      const body = JSON.parse(String(init?.body || "null"));
      requests.push({ url, body });
      if (url.endsWith("/index/start")) {
        return Response.json({
          protocolVersion: "lunar-ai-retrieval/v1",
          uploadId: "upload-1",
          phase: "receiving",
          receivedChunks: 0,
          totalChunks: 300,
          message: "ready",
        });
      }
      if (url.endsWith("/batch")) {
        const receivedChunks = body.sequence === 0 ? 256 : 300;
        return Response.json({
          protocolVersion: "lunar-ai-retrieval/v1",
          uploadId: "upload-1",
          phase: "receiving",
          receivedChunks,
          totalChunks: 300,
          message: "uploading",
        });
      }
      return Response.json({
        protocolVersion: "lunar-ai-retrieval/v1",
        indexId: "index-1",
        baseVersion: { generation: 3, revision: 12 },
        chunkCount: 300,
      });
    };
    const progress = [];
    const transport = createHttpAiRetrievalTransport(
      "http://retrieval.test/api/ai-editor/retrieval",
    );

    const result = await transport.index({
      conversationId: "conversation-1",
      documentId: "document-1",
      catalog: {
        baseVersion: { generation: 3, revision: 12 },
        totalCandidateCount: 300,
        totalCandidateCharacters: 1_500,
        chunks: Array.from({ length: 300 }, (_, index) => ({
          chunkId: `chunk-${index + 1}`,
          tagName: "p",
          text: `text-${index + 1}`,
          candidateIds: [`candidate-${index + 1}`],
        })),
      },
      onProgress(value) {
        progress.push(value);
      },
    });

    assert.deepEqual(result, { indexId: "index-1", chunkCount: 300 });
    assert.equal(requests.length, 4);
    assert.equal(requests[1].body.chunks.length, 256);
    assert.equal(requests[2].body.chunks.length, 44);
    assert.equal("candidateIds" in requests[1].body.chunks[0], false);
    assert.deepEqual(
      progress.map((value) => [value.phase, value.completedChunks]),
      [
        ["uploading", 256],
        ["uploading", 300],
        ["complete", 300],
      ],
    );
  });

  it("splits explicit inline and block LaTeX for MathLive rendering", () => {
    assert.deepEqual(
      parseMathContent("Use \\(x^2\\) and \\[\\frac{1}{2}\\]."),
      [
        { type: "text", value: "Use " },
        { type: "math", value: "x^2", display: "inline" },
        { type: "text", value: " and " },
        { type: "math", value: "\\frac{1}{2}", display: "block" },
        { type: "text", value: "." },
      ],
    );
  });

  it("supports dollar math without treating ordinary currency as a formula", () => {
    assert.deepEqual(parseMathContent("Solve $x+1$; cost $20 and tax $5."), [
      { type: "text", value: "Solve " },
      { type: "math", value: "x+1", display: "inline" },
      { type: "text", value: "; cost $20 and tax $5." },
    ]);
  });

  it("requires the endpoint from the environment in every mode", () => {
    assert.throws(
      () => createConfiguredAiEditTransport({}),
      /VITE_AI_EDITOR_ENDPOINT is required/,
    );
    assert.throws(
      () => createConfiguredAiEditTransport({ endpoint: "   " }),
      /VITE_AI_EDITOR_ENDPOINT is required/,
    );
    assert.equal(
      createConfiguredAiEditTransport({ endpoint: " https://ai.test/chat " })
        .label,
      "AI Service (SSE)",
    );
  });

  it("creates a versioned replace_text request from editor context", () => {
    const request = createAiEditRequest(createSnapshot(), {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Replace Beta with Gamma.",
      requestId: "request-1",
    });

    assert.deepEqual(request, {
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: "request-1",
      conversationId: "conversation-1",
      documentId: "document-1",
      baseVersion: { generation: 3, revision: 12 },
      instruction: "Replace Beta with Gamma.",
      allowedOperations: ["replace_text", "format_selection", "insert_math"],
      context: createSnapshot().context,
      contextScope: "surrounding",
      conversation: { exchanges: [], truncated: false },
    });
  });

  it("creates and parses an AI scope preprocessing exchange", () => {
    const request = createAiEditRequest(createSnapshot(), {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "帮我把全文的 Law Commission 的段落都加粗",
      requestId: "request-scope-1",
      requestMode: "scope-resolution",
    });
    assert.equal(request.requestMode, "scope-resolution");

    assert.deepEqual(
      parseAiEditTransportResponse({
        kind: "scope-resolution",
        protocolVersion: "lunar-ai-edit/v1",
        offsetUnit: "utf16-code-unit",
        requestId: request.requestId,
        scope: "document",
        summary: "用户要求修改全文",
      }, request.requestId),
      {
        kind: "scope-resolution",
        protocolVersion: "lunar-ai-edit/v1",
        offsetUnit: "utf16-code-unit",
        requestId: request.requestId,
        scope: "document",
        summary: "用户要求修改全文",
      },
    );
  });

  it("advertises replace_selection for a multi-text editor anchor", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = {
      kind: "multi_text",
      target: {
        sourceUnitKey: "paragraph-1",
        ranges: [
          { sourceKey: "text-1", from: 0, to: 6, expectedText: "Alpha " },
          { sourceKey: "text-2", from: 0, to: 4, expectedText: "Beta" },
        ],
        expectedText: "Alpha Beta",
      },
    };

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Shorten it.",
      requestId: "request-multi-1",
    });

    assert.deepEqual(request.allowedOperations, ["replace_selection"]);
  });

  it("does not advertise structural inline edits inside a code block", () => {
    const snapshot = createSnapshot();
    snapshot.context.focusNode = {
      sourceKey: "code-block-1",
      kind: "element",
      tagName: "pre",
    };

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Bold the selected code.",
      requestId: "request-code-1",
    });

    assert.deepEqual(request.allowedOperations, ["replace_text"]);
  });

  it("advertises a trusted text replacement for no-selection document discovery", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = { kind: "none" };
    snapshot.context.editCandidates = [
      {
        candidateId: "candidate-1",
        tagName: "p",
        text: "Beta",
        target: {
          sourceKey: "text-1",
          from: 0,
          to: 4,
          expectedText: "Beta",
        },
      },
    ];

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Change the Beta paragraph.",
      requestId: "request-discovery-1",
      contextScope: "full-document",
    });

    assert.deepEqual(request.allowedOperations, [
      "replace_text",
      "format_selection",
    ]);
    assert.equal(request.contextScope, "full-document");
  });

  it("advertises summary upsert for a complete semantic document structure", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = { kind: "none" };
    snapshot.context.documentStructure = {
      version: "semantic-blocks/v1",
      blocks: [{
        blockId: "block-1",
        kind: "paragraph",
        tagName: "p",
        text: "Complete document text",
      }],
      truncated: false,
    };

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Generate an English summary of the complete document.",
      requestId: "request-summary-1",
      contextScope: "full-document",
    });

    assert.deepEqual(request.allowedOperations, ["upsert_summary"]);
    snapshot.context.documentStructure.truncated = true;
    assert.equal(createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Generate an English summary of the complete document.",
    }).allowedOperations.includes("upsert_summary"), false);
  });

  it("groups large summary source chunks in reading order", () => {
    const chunks = [
      { chunkId: "chunk-1", text: "aaaa" },
      { chunkId: "chunk-2", text: "bbbb" },
      { chunkId: "chunk-3", text: "cccc" },
    ];

    assert.deepEqual(
      createAiSummaryChunkGroups(chunks, 8).map((group) =>
        group.map((chunk) => chunk.chunkId)
      ),
      [["chunk-1", "chunk-2"], ["chunk-3"]],
    );
  });

  it("measures serialized summary prompts and bisects oversized groups", () => {
    const documentStructure = {
      version: "semantic-blocks/v1",
      blocks: [{
        blockId: "block-1",
        kind: "paragraph",
        tagName: "p",
        text: "x".repeat(AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS),
      }],
      truncated: false,
    };
    assert.ok(getAiSummaryChunkPromptCharacters(
      "Generate a summary.",
      documentStructure,
    ) > AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS);
    assert.deepEqual(
      splitAiSummaryChunkGroup([
        { chunkId: "chunk-1", text: "aaaa" },
        { chunkId: "chunk-2", text: "bbbb" },
        { chunkId: "chunk-3", text: "cccc" },
        { chunkId: "chunk-4", text: "dddd" },
      ])?.map((group) => group.map((chunk) => chunk.chunkId)),
      [["chunk-1", "chunk-2"], ["chunk-3", "chunk-4"]],
    );
  });

  it("runs summary Map work with bounded concurrency and preserves result order", async () => {
    let activeWorkers = 0;
    let maximumActiveWorkers = 0;
    const results = await mapAiSummaryChunksWithConcurrency(
      [0, 1, 2, 3, 4, 5],
      async (value) => {
        activeWorkers += 1;
        maximumActiveWorkers = Math.max(
          maximumActiveWorkers,
          activeWorkers,
        );
        await new Promise((resolve) => setTimeout(resolve, 8 - value));
        activeWorkers -= 1;
        return `part-${value}`;
      },
    );

    assert.equal(maximumActiveWorkers, AI_SUMMARY_MAP_CONCURRENCY);
    assert.deepEqual(results, [
      "part-0",
      "part-1",
      "part-2",
      "part-3",
      "part-4",
      "part-5",
    ]);
  });

  it("creates and parses the map-stage summary envelope", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = { kind: "none" };
    snapshot.context.documentStructure = {
      version: "semantic-blocks/v1",
      blocks: [{
        blockId: "block-1",
        kind: "paragraph",
        tagName: "p",
        text: "One complete source chunk",
      }],
      truncated: false,
    };
    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Generate an English summary.",
      requestId: "request-summary-chunk-1",
      requestMode: "summary-chunk",
      summaryChunk: { chunkIndex: 1, totalChunks: 2 },
    });

    assert.equal(request.requestMode, "summary-chunk");
    assert.deepEqual(request.summaryChunk, { chunkIndex: 1, totalChunks: 2 });
    assert.deepEqual(parseAiEditTransportResponse({
      kind: "summary-chunk",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: request.requestId,
      chunkIndex: 1,
      totalChunks: 2,
      overview: "The first chunk defines the scope.",
      keyPoints: ["Alpha is defined."],
    }, request.requestId), {
      kind: "summary-chunk",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: request.requestId,
      chunkIndex: 1,
      totalChunks: 2,
      overview: "The first chunk defines the scope.",
      keyPoints: ["Alpha is defined."],
    });
  });

  it("advertises only summary upsert for the reduce-stage context", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = { kind: "none" };
    snapshot.context.documentSummaryParts = [
      {
        chunkIndex: 1,
        totalChunks: 2,
        overview: "The first part defines the scope.",
        keyPoints: ["Alpha is defined."],
      },
      {
        chunkIndex: 2,
        totalChunks: 2,
        overview: "The second part states the outcome.",
        keyPoints: ["Beta controls the result."],
      },
    ];
    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Generate an English summary.",
      requestId: "request-summary-reduce-1",
      requestMode: "summary-reduce",
    });

    assert.equal(request.requestMode, "summary-reduce");
    assert.deepEqual(request.allowedOperations, ["upsert_summary"]);
  });

  it("keeps complete candidate summaries compatible with older v1 contexts", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = { kind: "none" };
    snapshot.context.editCandidates = [{
      candidateId: "candidate-1",
      tagName: "p",
      text: "Complete document text",
      target: {
        sourceKey: "text-1",
        from: 0,
        to: 22,
        expectedText: "Complete document text",
      },
    }];
    snapshot.context.editCandidatesTruncated = false;

    assert.equal(createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Generate a summary.",
    }).allowedOperations.includes("upsert_summary"), true);
  });

  it("advertises replace_block_range for a multi-block editor anchor", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = {
      kind: "multi_block_text",
      target: {
        parentSourceKey: "section-1",
        sourceUnitKeys: ["paragraph-1", "paragraph-2"],
        start: { sourceKey: "text-1", from: 0, to: 5, expectedText: "Alpha" },
        end: { sourceKey: "text-2", from: 0, to: 4, expectedText: "Beta" },
        expectedText: "Alpha\nBeta",
      },
    };

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Merge it.",
      requestId: "request-block-1",
    });

    assert.deepEqual(request.allowedOperations, ["replace_block_range"]);
  });

  it("advertises set_math_latex for a trusted math anchor", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = {
      kind: "math",
      target: {
        sourceKey: "formula-1",
        expectedTagName: "span",
        expectedDisplay: "inline",
        expectedLatex: "x^2",
      },
    };

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Correct the first formula.",
      requestId: "request-math-1",
    });

    assert.deepEqual(request.allowedOperations, ["set_math_latex"]);
  });

  it("keeps selected text editing and selected-scope math editing compatible", () => {
    const snapshot = createSnapshot();
    snapshot.context.mathEditCandidates = [{
      candidateId: "math-candidate-1",
      display: "inline",
      latex: "x^2",
      target: {
        sourceKey: "formula-1",
        expectedTagName: "span",
        expectedDisplay: "inline",
        expectedLatex: "x^2",
      },
    }];

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Correct the first math.",
      requestId: "request-math-candidate-1",
    });

    assert.deepEqual(request.allowedOperations, [
      "replace_text",
      "format_selection",
      "insert_math",
      "set_math_latex",
    ]);
  });

  it("advertises trusted math editing for document-wide math candidates", () => {
    const snapshot = createSnapshot();
    snapshot.context.selection = { kind: "none" };
    snapshot.context.mathEditCandidates = [{
      candidateId: "math-candidate-1",
      display: "inline",
      latex: "x^2",
      target: {
        sourceKey: "formula-1",
        expectedTagName: "span",
        expectedDisplay: "inline",
        expectedLatex: "x^2",
      },
    }];
    snapshot.context.mathEditCandidatesTruncated = false;

    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "把全文第一个数学公式改为 x^3",
      requestId: "request-document-math-1",
      contextScope: "full-document",
    });

    assert.deepEqual(request.allowedOperations, [
      "replace_text",
      "set_math_latex",
    ]);
  });

  it("keeps only the newest bounded, complete conversation exchanges", () => {
    const exchanges = Array.from({ length: 7 }, (_, index) => ({
      instruction: `instruction-${index}`,
      response: `response-${index}`,
      outcome: index % 2 ? "accepted" : "message",
    }));

    const bounded = createBoundedAiConversation(exchanges);

    assert.equal(bounded.truncated, true);
    assert.equal(bounded.exchanges.length, 6);
    assert.equal(bounded.exchanges[0].instruction, "instruction-1");
    assert.equal(bounded.exchanges[5].response, "response-6");

    const clipped = createBoundedAiConversation([
      {
        instruction: "A".repeat(8_000),
        response: "B".repeat(8_000),
        outcome: "accepted",
      },
    ]);
    assert.equal(clipped.truncated, true);
    assert.equal(
      clipped.exchanges[0].instruction.length +
        clipped.exchanges[0].response.length,
      12_000,
    );

    const editBounded = createBoundedAiConversation([
      {
        instruction: "short",
        response: "done",
        outcome: "accepted",
        edit: { before: "A".repeat(8_000), after: "B".repeat(8_000) },
      },
    ]);
    const exchange = editBounded.exchanges[0];
    assert.equal(editBounded.truncated, true);
    assert.equal(
      exchange.instruction.length +
        exchange.response.length +
        exchange.edit.before.length +
        exchange.edit.after.length,
      12_000,
    );
  });

  it("rejects a response belonging to another request", () => {
    assert.throws(
      () =>
        parseAiEditTransportResponse(
          {
            kind: "message",
            protocolVersion: "lunar-ai-edit/v1",
            offsetUnit: "utf16-code-unit",
            requestId: "request-2",
            message: "Done",
          },
          "request-1",
        ),
      (error) =>
        error instanceof AiEditTransportError &&
        error.code === "request-mismatch",
    );
  });

  it("parses an exhaustive literal resolution response", () => {
    assert.deepEqual(
      parseAiEditTransportResponse(
        {
          kind: "literal-resolution",
          protocolVersion: "lunar-ai-edit/v1",
          offsetUnit: "utf16-code-unit",
          requestId: "request-1",
          matchText: "prepared by",
          replacementText: "issued by",
          summary: "Replace every occurrence",
        },
        "request-1",
      ),
      {
        kind: "literal-resolution",
        protocolVersion: "lunar-ai-edit/v1",
        offsetUnit: "utf16-code-unit",
        requestId: "request-1",
        matchText: "prepared by",
        replacementText: "issued by",
        summary: "Replace every occurrence",
      },
    );
  });

  it("parses and validates an exhaustive literal formatting response", () => {
    const response = {
      kind: "literal-format-resolution",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: "request-1",
      matchText: "Law Commission",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every occurrence",
    };
    assert.deepEqual(
      parseAiEditTransportResponse(response, "request-1"),
      response,
    );

    assert.throws(
      () => parseAiEditTransportResponse({
        ...response,
        addTags: ["script"],
      }, "request-1"),
      (error) =>
        error instanceof AiEditTransportError &&
        error.code === "invalid-response",
    );
    assert.throws(
      () => parseAiEditTransportResponse({
        ...response,
        addTags: ["i"],
        removeTags: ["i"],
      }, "request-1"),
      (error) =>
        error instanceof AiEditTransportError &&
        error.code === "invalid-response",
    );
  });

  it("sends JSON and preserves an untrusted proposal for editor validation", async () => {
    const snapshot = createSnapshot();
    const request = createAiEditRequest(snapshot, {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Replace Beta with Gamma.",
      requestId: "request-1",
    });
    const proposal = {
      protocolVersion: request.protocolVersion,
      offsetUnit: request.offsetUnit,
      requestId: request.requestId,
      proposalId: "proposal-1",
      baseVersion: request.baseVersion,
      summary: "Replace selected text.",
      operations: [],
    };
    let sentBody;
    globalThis.fetch = async (_input, init) => {
      sentBody = JSON.parse(String(init?.body));
      return new Response(
        JSON.stringify({
          kind: "proposal",
          protocolVersion: request.protocolVersion,
          offsetUnit: request.offsetUnit,
          requestId: request.requestId,
          proposal,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    };

    const response = await createHttpAiEditTransport(
      "https://ai.test/chat",
    ).send(request);

    assert.deepEqual(sentBody, request);
    assert.equal(response.kind, "proposal");
    assert.deepEqual(response.proposal, proposal);
  });

  it("surfaces a structured service error", async () => {
    const request = createAiEditRequest(createSnapshot(), {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Replace Beta with Gamma.",
      requestId: "request-1",
    });
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({ error: { message: "Gateway unavailable" } }),
        {
          status: 503,
          statusText: "Service Unavailable",
          headers: { "Content-Type": "application/json" },
        },
      );

    await assert.rejects(
      () => createHttpAiEditTransport("https://ai.test/chat").send(request),
      /503 Gateway unavailable/,
    );
  });

  it("surfaces the first service validation issue", async () => {
    const request = createAiEditRequest(createSnapshot(), {
      conversationId: "conversation-1",
      documentId: "document-1",
      instruction: "Replace Beta with Gamma.",
      requestId: "request-1",
    });
    globalThis.fetch = async () =>
      new Response(
        JSON.stringify({
          error: {
            message: "The request is invalid.",
            issues: [{
              path: "context.budget.truncatedSourceKeys",
              message: "Too many items",
            }],
          },
        }),
        {
          status: 400,
          headers: { "Content-Type": "application/json" },
        },
      );

    await assert.rejects(
      () => createHttpAiEditTransport("https://ai.test/chat").send(request),
      /400 The request is invalid.*context\.budget\.truncatedSourceKeys: Too many items/,
    );
  });
});
