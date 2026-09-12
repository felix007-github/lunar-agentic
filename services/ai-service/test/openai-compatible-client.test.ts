import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { OpenAiCompatibleChatClient } from "../src/llm/openai-compatible-client.js";

describe("OpenAI-compatible Gateway client", () => {
  it("calls the configured Chat Completions endpoint with tenant authentication", async () => {
    let capturedRequest: Request | undefined;
    const fakeFetch: typeof fetch = async (input, init) => {
      capturedRequest = input instanceof Request
        ? input
        : new Request(input, init);
      return new Response(
        JSON.stringify({
          id: "completion-1",
          object: "chat.completion",
          created: 1,
          model: "company-model",
          choices: [
            {
              index: 0,
              message: {
                role: "assistant",
                content: '{"kind":"message","message":"ok"}',
              },
              finish_reason: "stop",
            },
          ],
          usage: {
            prompt_tokens: 10,
            completion_tokens: 5,
            total_tokens: 15,
          },
        }),
        {
          status: 200,
          headers: {
            "content-type": "application/json",
            "x-request-id": "gateway-request-1",
          },
        },
      );
    };
    const client = new OpenAiCompatibleChatClient({
      endpoint: "https://gateway.example.test/v1/",
      tenantKey: "tenant-key",
      model: "company-model",
      timeoutMs: 30_000,
      maxRetries: 0,
      fetch: fakeFetch,
    });
    const signal = new AbortController().signal;

    const response = await client.complete({
      messages: [
        { role: "system", content: "Return JSON." },
        { role: "user", content: "Edit this." },
      ],
      signal,
    });

    assert.equal(response.content, '{"kind":"message","message":"ok"}');
    assert.equal(
      capturedRequest?.url,
      "https://gateway.example.test/v1/chat/completions",
    );
    assert.equal(
      capturedRequest?.headers.get("authorization"),
      "Bearer tenant-key",
    );
    const body = JSON.parse((await capturedRequest?.text()) ?? "null");
    assert.equal(body.model, "company-model");
    assert.equal(body.stream, false);
    assert.deepEqual(body.messages, [
      { role: "system", content: "Return JSON." },
      { role: "user", content: "Edit this." },
    ]);
  });
});
