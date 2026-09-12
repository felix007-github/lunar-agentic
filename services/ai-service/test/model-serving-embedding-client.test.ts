import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ModelServingEmbeddingClient } from "../src/llm/model-serving-embedding-client.js";

describe("model-serving embedding client", () => {
  it("uses the ACP model-serving contract and bounded batches", async () => {
    const calls: Array<{ url: string; body: unknown; authorization?: string }> = [];
    const fakeFetch: typeof fetch = async (input, init) => {
      const body = JSON.parse(String(init?.body)) as { texts: string[] };
      calls.push({
        url: String(input),
        body,
        ...(init?.headers &&
        typeof init.headers === "object" &&
        !Array.isArray(init.headers) &&
        "authorization" in init.headers
          ? { authorization: String(init.headers.authorization) }
          : {}),
      });
      return new Response(
        JSON.stringify({
          vectors: body.texts.map((text, index) => [text.length, index + 1]),
        }),
        { status: 200, headers: { "content-type": "application/json" } }
      );
    };
    const client = new ModelServingEmbeddingClient({
      endpoint: "https://embeddings.example.test/",
      apiKey: "embedding-key",
      model: "multilingual/model",
      timeoutMs: 5_000,
      maxRetries: 0,
      batchSize: 2,
      fetch: fakeFetch,
    });

    const vectors = await client.embed(["one", "two", "three"]);

    assert.deepEqual(vectors, [
      [3, 1],
      [3, 2],
      [5, 1],
    ]);
    assert.equal(calls.length, 2);
    assert.equal(
      calls[0]?.url,
      "https://embeddings.example.test/v1/embeddings/multilingual%2Fmodel"
    );
    assert.deepEqual(calls[0]?.body, { texts: ["one", "two"] });
    assert.equal(calls[0]?.authorization, "Bearer embedding-key");
  });

  it("accepts an internal model-serving endpoint without an API key", async () => {
    const client = new ModelServingEmbeddingClient({
      endpoint: "http://embeddings.internal",
      model: "uk-embedding",
      timeoutMs: 5_000,
      maxRetries: 0,
      batchSize: 64,
      fetch: async (_input, init) => {
        const headers = init?.headers as Record<string, string>;
        assert.equal(headers.authorization, undefined);
        return new Response(JSON.stringify({ vectors: [[1, 0, 0]] }), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      },
    });

    assert.deepEqual(await client.embed(["licence"]), [[1, 0, 0]]);
  });

  it("rejects malformed vectors instead of writing them to Qdrant", async () => {
    const client = new ModelServingEmbeddingClient({
      endpoint: "http://embeddings.internal",
      model: "multilingual-model",
      timeoutMs: 5_000,
      maxRetries: 0,
      batchSize: 64,
      fetch: async () =>
        new Response(JSON.stringify({ vectors: [[1, Number.NaN]] }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    });

    await assert.rejects(client.embed(["invalid"]), (error: unknown) => {
      assert.ok(error instanceof Error);
      assert.match(error.message, /request failed/);
      assert.ok(error.cause instanceof Error);
      assert.match(error.cause.message, /invalid vectors/);
      return true;
    });
  });
});
