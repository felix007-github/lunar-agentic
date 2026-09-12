import assert from "node:assert/strict";
import type { AddressInfo } from "node:net";
import { describe, it } from "node:test";
import { buildApp } from "../src/app.js";
import { aiEditTransportResponseSchema } from "../src/protocol/lunar-ai-edit-v1.js";
import { createProposal, createRequest } from "./fixtures.js";

describe("AI service real HTTP boundary", () => {
  it("returns a Lunar-valid proposal over TCP", async () => {
    const app = await buildApp({
      provider: {
        id: "http-e2e-static-proposal",
        async respond(request) {
          return { kind: "proposal", proposal: createProposal(request) };
        },
      },
      corsOrigins: ["http://localhost:5000"],
    });
    await app.listen({ host: "127.0.0.1", port: 0 });
    try {
      const address = app.server.address() as AddressInfo;
      const request = createRequest();
      const response = await fetch(
        `http://127.0.0.1:${address.port}/api/ai-editor/chat`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Origin: "http://localhost:5000",
          },
          body: JSON.stringify(request),
        },
      );

      assert.equal(response.status, 200);
      assert.equal(
        response.headers.get("access-control-allow-origin"),
        "http://localhost:5000",
      );
      const payload = aiEditTransportResponseSchema.parse(
        await response.json(),
      );
      assert.equal(payload.kind, "proposal");
      assert.equal(payload.requestId, request.requestId);
      if (payload.kind === "proposal") {
        const operation = payload.proposal.operations[0];
        assert.equal(
          operation?.type === "replace_text" ? operation.value : undefined,
          "Gamma",
        );
        assert.deepEqual(payload.proposal.baseVersion, request.baseVersion);
      }
    } finally {
      await app.close();
    }
  });

  it("returns a combined selection-format proposal over TCP", async () => {
    const app = await buildApp({
      provider: {
        id: "http-e2e-static-format-proposal",
        async respond(request) {
          if (request.context.selection.kind !== "text") {
            return { kind: "message", message: "Expected one text selection." };
          }
          return {
            kind: "proposal",
            proposal: createProposal(request, {
              summary: "Bold and italicize the selected text",
              operations: [{
                operationId: "operation-format-1",
                type: "format_selection",
                target: { ...request.context.selection.range },
                addTags: ["b", "i"],
                removeTags: [],
              }],
            }),
          };
        },
      },
      corsOrigins: ["http://localhost:5000"],
    });
    await app.listen({ host: "127.0.0.1", port: 0 });
    try {
      const address = app.server.address() as AddressInfo;
      const request = createRequest();
      request.instruction = "Bold and italicize the selected text.";
      request.allowedOperations = ["format_selection"];
      const response = await fetch(
        `http://127.0.0.1:${address.port}/api/ai-editor/chat`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Origin: "http://localhost:5000",
          },
          body: JSON.stringify(request),
        },
      );

      assert.equal(response.status, 200);
      const payload = aiEditTransportResponseSchema.parse(
        await response.json(),
      );
      assert.equal(payload.kind, "proposal");
      if (payload.kind === "proposal") {
        assert.deepEqual(payload.proposal.operations, [{
          operationId: "operation-format-1",
          type: "format_selection",
          target: request.context.selection.kind === "text"
            ? request.context.selection.range
            : undefined,
          addTags: ["b", "i"],
          removeTags: [],
        }]);
      }
    } finally {
      await app.close();
    }
  });
});
