import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { buildApp } from "../src/app.js";
import {
  AiProviderOutputError,
  type AiProvider,
  UnconfiguredAiProvider,
} from "../src/providers/provider.js";
import { createProposal, createRequest } from "./fixtures.js";
import { AI_RETRIEVAL_PROTOCOL_VERSION } from "../src/protocol/hybrid-retrieval.js";
import type { RetrievalService } from "../src/retrieval/types.js";

const testCorsOrigins = ["http://localhost:5000"] as const;

function buildTestApp(provider: AiProvider = new UnconfiguredAiProvider()) {
  return buildApp({ provider, corsOrigins: testCorsOrigins });
}

function providerReturning(value: unknown): AiProvider {
  return {
    id: "test",
    async respond() {
      return value;
    },
  };
}

const retrievalRequest = {
  protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
  conversationId: "conversation-1",
  documentId: "document-1",
  baseVersion: { generation: 1, revision: 2 },
  chunks: [{ chunkId: "chunk-1", tagName: "p", text: "Alpha" }],
};

describe("AI service HTTP contract", () => {
  it("reports health without a configured provider", async () => {
    const app = await buildTestApp();
    const response = await app.inject({ method: "GET", url: "/health" });
    assert.equal(response.statusCode, 200);
    assert.deepEqual(response.json(), {
      status: "ok",
      service: "wukong-redline-ai",
      protocolVersion: "lunar-ai-edit/v1",
      provider: "unconfigured",
      retrieval: "unconfigured",
    });
    await app.close();
  });

  it("wraps a normal provider message with request correlation", async () => {
    const request = createRequest();
    const app = await buildTestApp(
      providerReturning({ kind: "message", message: "No edit needed." })
    );
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: request,
    });
    assert.equal(response.statusCode, 200);
    assert.deepEqual(response.json(), {
      kind: "message",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: request.requestId,
      message: "No edit needed.",
    });
    await app.close();
  });

  it("wraps an AI scope preprocessing result with request correlation", async () => {
    const request = createRequest();
    request.requestMode = "scope-resolution";
    const app = await buildTestApp(
      providerReturning({
        kind: "scope-resolution",
        scope: "document",
        summary: "The instruction targets the whole document",
      })
    );
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: request,
    });
    assert.equal(response.statusCode, 200);
    assert.deepEqual(response.json(), {
      kind: "scope-resolution",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: request.requestId,
      scope: "document",
      summary: "The instruction targets the whole document",
    });
    await app.close();
  });

  it("wraps a literal resolution request for exhaustive editor matching", async () => {
    const request = createRequest();
    const app = await buildTestApp(
      providerReturning({
        kind: "literal-resolution",
        matchText: "prepared by",
        replacementText: "issued by",
        summary: "Replace every occurrence",
      })
    );
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: request,
    });
    assert.equal(response.statusCode, 200);
    assert.deepEqual(response.json(), {
      kind: "literal-resolution",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: request.requestId,
      matchText: "prepared by",
      replacementText: "issued by",
      summary: "Replace every occurrence",
    });
    await app.close();
  });

  it("wraps a literal formatting resolution request for exhaustive editor matching", async () => {
    const request = createRequest();
    const app = await buildTestApp(
      providerReturning({
        kind: "literal-format-resolution",
        matchText: "Law Commission",
        targetScope: "matches",
        addTags: ["b"],
        removeTags: [],
        summary: "Bold every occurrence",
      })
    );
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: request,
    });
    assert.equal(response.statusCode, 200);
    assert.deepEqual(response.json(), {
      kind: "literal-format-resolution",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: request.requestId,
      matchText: "Law Commission",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every occurrence",
    });
    await app.close();
  });

  it("returns a validated proposal envelope", async () => {
    const request = createRequest();
    const proposal = createProposal(request);
    const app = await buildTestApp(
      providerReturning({ kind: "proposal", proposal })
    );
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: request,
    });
    assert.equal(response.statusCode, 200);
    assert.deepEqual(response.json(), {
      kind: "proposal",
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: request.requestId,
      proposal,
    });
    await app.close();
  });

  it("rejects invalid requests before calling the provider", async () => {
    let called = false;
    const provider: AiProvider = {
      id: "test",
      async respond() {
        called = true;
        return { kind: "message", message: "unexpected" };
      },
    };
    const app = await buildTestApp(provider);
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: { ...createRequest(), protocolVersion: "unknown" },
    });
    assert.equal(response.statusCode, 400);
    assert.equal(response.json().error.code, "invalid-request");
    assert.equal(called, false);
    await app.close();
  });

  it("rejects invalid provider output", async () => {
    const app = await buildTestApp(
      providerReturning({ kind: "proposal", proposal: {} })
    );
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: createRequest(),
    });
    assert.equal(response.statusCode, 502);
    assert.equal(response.json().error.code, "invalid-provider-response");
    await app.close();
  });

  it("rejects a proposal from another request", async () => {
    const request = createRequest();
    const proposal = createProposal(request, { requestId: "request-other" });
    const app = await buildTestApp(
      providerReturning({ kind: "proposal", proposal })
    );
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: request,
    });
    assert.equal(response.statusCode, 502);
    assert.equal(response.json().error.code, "request-mismatch");
    await app.close();
  });

  it("returns 503 when no model provider is configured", async () => {
    const app = await buildTestApp();
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: createRequest(),
    });
    assert.equal(response.statusCode, 503);
    assert.equal(response.json().error.code, "provider-unavailable");
    await app.close();
  });

  it("reports malformed model output without exposing its contents", async () => {
    const app = await buildTestApp({
      id: "test",
      async respond() {
        throw new AiProviderOutputError();
      },
    });
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/chat",
      payload: createRequest(),
    });
    assert.equal(response.statusCode, 502);
    assert.deepEqual(response.json(), {
      error: {
        code: "invalid-provider-response",
        message: "The AI model returned an invalid result.",
      },
    });
    await app.close();
  });

  it("keeps consolidation chat separate from validation", async () => {
    const app = await buildTestApp({
      id: "test",
      async respond() {
        return { kind: "message", message: "unused" };
      },
      async chatConsolidation() {
        return { message: "How can I help with this review?" };
      },
    });
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/consolidation/chat",
      payload: {
        protocolVersion: "consolidation-chat/v1",
        requestId: "chat-1",
        documentId: "document-1",
        message: "test",
        history: [],
        reviewSummary: {
          totalAmendments: 81,
          validatedAmendments: 0,
          amendmentsNeedingReview: 0,
        },
      },
    });
    assert.equal(response.statusCode, 200);
    assert.deepEqual(response.json(), {
      protocolVersion: "consolidation-chat/v1",
      requestId: "chat-1",
      message: "How can I help with this review?",
    });
    await app.close();
  });

  it("exposes the version-bound retrieval index and search endpoints", async () => {
    const retrieval: RetrievalService = {
      id: "test-retrieval",
      async index(request) {
        return {
          protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
          indexId: "index-1",
          baseVersion: request.baseVersion,
          chunkCount: request.chunks.length,
        };
      },
      async search(request) {
        return {
          protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
          indexId: "index-1",
          baseVersion: request.baseVersion,
          hits: [{ chunkId: "chunk-1", rank: 1, score: 0.1, denseRank: 1 }],
        };
      },
    };
    const app = await buildApp({
      provider: new UnconfiguredAiProvider(),
      retrieval,
      corsOrigins: testCorsOrigins,
    });
    const indexResponse = await app.inject({
      method: "POST",
      url: "/api/ai-editor/retrieval/index",
      payload: retrievalRequest,
    });
    assert.equal(indexResponse.statusCode, 200);
    assert.equal(indexResponse.json().chunkCount, 1);

    const startResponse = await app.inject({
      method: "POST",
      url: "/api/ai-editor/retrieval/index/start",
      payload: {
        protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
        conversationId: retrievalRequest.conversationId,
        documentId: retrievalRequest.documentId,
        baseVersion: retrievalRequest.baseVersion,
        totalChunks: 1,
      },
    });
    assert.equal(startResponse.statusCode, 200);
    const uploadId = startResponse.json().uploadId;
    assert.equal(typeof uploadId, "string");

    const batchResponse = await app.inject({
      method: "POST",
      url: `/api/ai-editor/retrieval/index/${uploadId}/batch`,
      payload: {
        protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
        sequence: 0,
        chunks: retrievalRequest.chunks,
      },
    });
    assert.equal(batchResponse.statusCode, 200);
    assert.equal(batchResponse.json().receivedChunks, 1);

    const commitResponse = await app.inject({
      method: "POST",
      url: `/api/ai-editor/retrieval/index/${uploadId}/commit`,
      payload: { protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION },
    });
    assert.equal(commitResponse.statusCode, 200);
    assert.equal(commitResponse.json().chunkCount, 1);

    const eventsResponse = await app.inject({
      method: "GET",
      url: `/api/ai-editor/retrieval/index/${uploadId}/events`,
    });
    assert.equal(eventsResponse.statusCode, 200);
    assert.match(eventsResponse.body, /event: progress/);
    assert.match(eventsResponse.body, /"phase":"complete"/);

    const searchResponse = await app.inject({
      method: "POST",
      url: "/api/ai-editor/retrieval/search",
      payload: {
        ...retrievalRequest,
        chunks: undefined,
        instruction: "find Alpha",
        limit: 10,
      },
    });
    assert.equal(searchResponse.statusCode, 200);
    assert.equal(searchResponse.json().hits[0].chunkId, "chunk-1");
    await app.close();
  });

  it("fails closed when hybrid retrieval is not configured", async () => {
    const app = await buildTestApp();
    const response = await app.inject({
      method: "POST",
      url: "/api/ai-editor/retrieval/index",
      payload: retrievalRequest,
    });
    assert.equal(response.statusCode, 503);
    assert.equal(response.json().error.code, "retrieval-unavailable");
    await app.close();
  });
});
