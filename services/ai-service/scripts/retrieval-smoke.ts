import assert from "node:assert/strict";
import { buildApp } from "../src/app.js";
import { readConfig } from "../src/config.js";
import {
  retrievalIndexResponseSchema,
  retrievalSearchResponseSchema,
} from "../src/protocol/hybrid-retrieval.js";
import { createConfiguredAiProvider } from "../src/providers/configured-provider.js";
import { createConfiguredRetrievalService } from "../src/retrieval/configured-retrieval.js";

const config = readConfig();
if (config.retrievalMode !== "qdrant") {
  throw new Error(
    "RETRIEVAL_PROVIDER must be qdrant for the retrieval smoke test."
  );
}

const qdrantHealth = await fetch(
  `${config.retrieval.qdrant.url.replace(/\/+$/, "")}/healthz`,
  config.retrieval.qdrant.apiKey
    ? { headers: { "api-key": config.retrieval.qdrant.apiKey } }
    : undefined
);
if (!qdrantHealth.ok) {
  throw new Error(`Qdrant health check failed with HTTP ${qdrantHealth.status}.`);
}

const app = await buildApp({
  provider: createConfiguredAiProvider(config),
  retrieval: createConfiguredRetrievalService(config),
  corsOrigins: config.corsOrigins,
});
const baseVersion = { generation: 1, revision: 0 };
const identity = {
  protocolVersion: "lunar-ai-retrieval/v1" as const,
  conversationId: "retrieval-smoke-conversation",
  documentId: "retrieval-smoke-document",
  baseVersion,
};

try {
  const indexResponse = await app.inject({
    method: "POST",
    url: "/api/ai-editor/retrieval/index",
    payload: {
      ...identity,
      chunks: [
        {
          chunkId: "retrieval-smoke-revoke",
          tagName: "p",
          text: "The Minister may revoke the licence after giving written notice.",
        },
        {
          chunkId: "retrieval-smoke-appeal",
          tagName: "h2",
          text: "Section 116: Appeal against the Minister's decision.",
        },
        {
          chunkId: "retrieval-smoke-commencement",
          tagName: "p",
          text: "This Act comes into force on a day appointed by Order.",
        },
      ],
    },
  });
  assert.equal(indexResponse.statusCode, 200, indexResponse.body);
  const index = retrievalIndexResponseSchema.parse(indexResponse.json());
  assert.equal(index.chunkCount, 3);

  const semanticResponse = await app.inject({
    method: "POST",
    url: "/api/ai-editor/retrieval/search",
    payload: {
      ...identity,
      instruction: "找到部长可以撤销许可证的条款",
      limit: 3,
    },
  });
  assert.equal(semanticResponse.statusCode, 200, semanticResponse.body);
  const semantic = retrievalSearchResponseSchema.parse(semanticResponse.json());
  const semanticHit = semantic.hits.find(
    (hit) => hit.chunkId === "retrieval-smoke-revoke"
  );
  assert.ok(semanticHit, "The multilingual query did not retrieve the English target.");
  assert.ok(semanticHit.denseRank, "The target was not recalled by dense retrieval.");

  const lexicalResponse = await app.inject({
    method: "POST",
    url: "/api/ai-editor/retrieval/search",
    payload: {
      ...identity,
      instruction: "Section 116 appeal",
      limit: 3,
    },
  });
  assert.equal(lexicalResponse.statusCode, 200, lexicalResponse.body);
  const lexical = retrievalSearchResponseSchema.parse(lexicalResponse.json());
  const lexicalHit = lexical.hits.find(
    (hit) => hit.chunkId === "retrieval-smoke-appeal"
  );
  assert.ok(lexicalHit, "The exact legal reference was not retrieved.");
  assert.ok(lexicalHit.lexicalRank, "The target was not recalled by lexical retrieval.");

  const staleResponse = await app.inject({
    method: "POST",
    url: "/api/ai-editor/retrieval/search",
    payload: {
      ...identity,
      baseVersion: { ...baseVersion, revision: 1 },
      instruction: "licence",
      limit: 3,
    },
  });
  assert.equal(staleResponse.statusCode, 409, staleResponse.body);

  console.log(
    JSON.stringify(
      {
        retrieval: "qdrant-minisearch-rrf",
        embeddingProvider: config.retrieval.embedding.provider,
        embeddingModel: config.retrieval.embedding.model,
        indexCount: index.chunkCount,
        multilingualDenseRank: semanticHit.denseRank,
        lexicalRank: lexicalHit.lexicalRank,
        staleVersionStatus: staleResponse.statusCode,
      },
      null,
      2
    )
  );
} finally {
  await app.close();
}
