import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { readConfig } from "../src/config.js";
import { createConfiguredAiProvider } from "../src/providers/configured-provider.js";

const baseEnvironment = {
  NODE_ENV: "test",
  HOST: "127.0.0.1",
  PORT: "8001",
  CORS_ORIGINS: "http://localhost:5000,http://127.0.0.1:5000",
  AI_PROVIDER: "none",
  RETRIEVAL_PROVIDER: "none",
} satisfies NodeJS.ProcessEnv;

describe("AI service configuration", () => {
  it("rejects startup when required runtime configuration is absent", () => {
    assert.throws(
      () => readConfig({}),
      /NODE_ENV|HOST|PORT|CORS_ORIGINS|AI_PROVIDER/
    );
  });

  it("reads the complete base configuration from the environment", () => {
    const config = readConfig(baseEnvironment);
    assert.equal(config.nodeEnvironment, "test");
    assert.equal(config.providerMode, "none");
    assert.equal(config.retrievalMode, "none");
    assert.equal(config.host, "127.0.0.1");
    assert.equal(config.port, 8001);
    assert.deepEqual(config.corsOrigins, [
      "http://localhost:5000",
      "http://127.0.0.1:5000",
    ]);
  });

  it("keeps the provider unconfigured when explicitly selected", () => {
    const config = readConfig(baseEnvironment);
    assert.equal(config.providerMode, "none");
    assert.equal(createConfiguredAiProvider(config).id, "unconfigured");
  });

  it("rejects unknown provider modes", () => {
    assert.throws(
      () =>
        readConfig({
          ...baseEnvironment,
          AI_PROVIDER: "mock",
        }),
      /AI_PROVIDER/
    );
  });

  it("allows an explicit unconfigured provider in development", () => {
    const config = readConfig({
      ...baseEnvironment,
      NODE_ENV: "development",
      AI_PROVIDER: "none",
    });
    assert.equal(config.providerMode, "none");
  });

  it("requires the complete Gateway configuration when the real provider is selected", () => {
    assert.throws(
      () =>
        readConfig({
          ...baseEnvironment,
          AI_PROVIDER: "gateway",
        }),
      /endpoint|tenantKey|model|timeoutMs|maxRetries/
    );
  });

  it("does not supply a hard-coded Gateway endpoint", () => {
    assert.throws(
      () =>
        readConfig({
          ...baseEnvironment,
          AI_PROVIDER: "gateway",
          AI_GATEWAY_TENANT_KEY: "tenant-key",
          AI_MODEL: "company-model",
          AI_TIMEOUT_MS: "60000",
          AI_MAX_RETRIES: "2",
        }),
      /endpoint/
    );
  });

  it("creates the OpenAI-compatible Gateway provider", () => {
    const config = readConfig({
      ...baseEnvironment,
      NODE_ENV: "production",
      AI_PROVIDER: "gateway",
      AI_GATEWAY_ENDPOINT: "https://gateway.example.test/v1",
      AI_GATEWAY_TENANT_KEY: "tenant-key",
      AI_MODEL: "company-model",
      AI_TIMEOUT_MS: "45000",
      AI_MAX_RETRIES: "1",
    });
    assert.equal(config.providerMode, "gateway");
    assert.deepEqual(config.gateway, {
      endpoint: "https://gateway.example.test/v1",
      tenantKey: "tenant-key",
      model: "company-model",
      timeoutMs: 45_000,
      maxRetries: 1,
    });
    assert.equal(
      createConfiguredAiProvider(config).id,
      "openai-compatible-gateway"
    );
  });

  it("requires complete embedding and Qdrant configuration", () => {
    assert.throws(
      () => readConfig({ ...baseEnvironment, RETRIEVAL_PROVIDER: "qdrant" }),
      /embedding|qdrant|endpoint|model|collection/
    );
  });

  it("reads the multilingual Qdrant retrieval configuration", () => {
    const config = readConfig({
      ...baseEnvironment,
      RETRIEVAL_PROVIDER: "qdrant",
      AI_EMBEDDING_ENDPOINT: "https://embedding.example.test/v1",
      AI_EMBEDDING_API_KEY: "embedding-key",
      AI_EMBEDDING_MODEL: "multilingual-e5-large",
      AI_EMBEDDING_TIMEOUT_MS: "60000",
      AI_EMBEDDING_MAX_RETRIES: "2",
      AI_EMBEDDING_BATCH_SIZE: "64",
      QDRANT_URL: "http://127.0.0.1:6333",
      QDRANT_COLLECTION: "lunar_ai_chunks",
      QDRANT_TIMEOUT_MS: "60000",
    });
    assert.equal(config.retrievalMode, "qdrant");
    assert.equal(config.retrieval.embedding.provider, "openai-compatible");
    assert.equal(config.retrieval.embedding.model, "multilingual-e5-large");
    assert.equal(config.retrieval.qdrant.collection, "lunar_ai_chunks");
  });

  it("reads the ACP model-serving embedding contract without an API key", () => {
    const config = readConfig({
      ...baseEnvironment,
      RETRIEVAL_PROVIDER: "qdrant",
      AI_EMBEDDING_PROVIDER: "model-serving",
      AI_EMBEDDING_ENDPOINT: "http://embeddings.internal",
      AI_EMBEDDING_MODEL: "multilingual-model",
      AI_EMBEDDING_TIMEOUT_MS: "60000",
      AI_EMBEDDING_MAX_RETRIES: "2",
      AI_EMBEDDING_BATCH_SIZE: "64",
      QDRANT_URL: "http://127.0.0.1:6333",
      QDRANT_COLLECTION: "lunar_ai_chunks",
      QDRANT_TIMEOUT_MS: "60000",
    });
    assert.equal(config.retrievalMode, "qdrant");
    assert.deepEqual(config.retrieval.embedding, {
      provider: "model-serving",
      endpoint: "http://embeddings.internal",
      model: "multilingual-model",
      timeoutMs: 60_000,
      maxRetries: 2,
      batchSize: 64,
    });
  });
});
