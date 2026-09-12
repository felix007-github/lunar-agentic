import { buildApp } from "../src/app.js";
import { readConfig } from "../src/config.js";
import { createConfiguredAiProvider } from "../src/providers/configured-provider.js";

const config = readConfig();
if (config.providerMode !== "gateway") {
  throw new Error("AI_PROVIDER must be gateway for the Gateway smoke test.");
}
const provider = createConfiguredAiProvider(config);
// The Gateway client converts upstream failures to a safe error containing
// only an HTTP status and request ID, so Fastify diagnostics cannot expose the
// tenant key or response body.
const app = await buildApp({
  provider,
  corsOrigins: config.corsOrigins,
  logger: true,
});

try {
  const response = await app.inject({
    method: "POST",
    url: "/api/ai-editor/chat",
    payload: {
      protocolVersion: "lunar-ai-edit/v1",
      offsetUnit: "utf16-code-unit",
      requestId: "gateway-smoke-request",
      conversationId: "gateway-smoke-conversation",
      documentId: "gateway-smoke-document",
      baseVersion: { generation: 1, revision: 0 },
      instruction: "把选中的 Beta 改成 Gamma。",
      allowedOperations: ["replace_text"],
      contextScope: "surrounding",
      conversation: { exchanges: [], truncated: false },
      context: {
        selection: {
          kind: "text",
          range: {
            sourceKey: "gateway-smoke-text",
            from: 0,
            to: 4,
            expectedText: "Beta",
          },
        },
        focusNode: {
          sourceKey: "gateway-smoke-paragraph",
          kind: "element",
          tagName: "p",
          html: "<p>Beta</p>",
        },
        budget: {
          maxContentCharacters: 32_000,
          usedContentCharacters: 11,
          truncated: false,
          omittedNearbyNodeCount: 0,
          truncatedSourceKeys: [],
        },
      },
    },
  });

  console.log(
    JSON.stringify(
      {
        provider: provider.id,
        statusCode: response.statusCode,
        response: response.json(),
      },
      null,
      2,
    ),
  );
  if (response.statusCode >= 400) {
    process.exitCode = 1;
  }
} finally {
  await app.close();
}
