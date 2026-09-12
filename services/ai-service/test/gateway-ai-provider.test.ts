import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type {
  ChatModelClient,
  ChatModelRequest,
} from "../src/llm/chat-model-client.js";
import { GatewayAiProvider } from "../src/providers/gateway-ai-provider.js";
import { AiProviderOutputError } from "../src/providers/provider.js";
import {
  createBatchReplaceRequest,
  createDocumentMathCandidateRequest,
  createDocumentCandidateRequest,
  createDocumentStructureRequest,
  createMathCandidateRequest,
  createMathRequest,
  createMultiBlockTextRequest,
  createMultiTextRequest,
  createNodeCandidateRequest,
  createRequest,
  createSummaryChunkRequest,
  createSummaryReduceRequest,
} from "./fixtures.js";

function modelReturning(
  content: string,
  onRequest?: (request: ChatModelRequest) => void,
): ChatModelClient {
  return {
    async complete(request) {
      onRequest?.(request);
      return { content };
    },
  };
}

function operationTarget(operation: unknown): any {
  return operation && typeof operation === "object" && "target" in operation
    ? operation.target
    : undefined;
}

describe("Gateway AI provider", () => {
  it("returns one ordered map-stage summary without creating a proposal", async () => {
    const request = createSummaryChunkRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "document_summary",
      title: "Content Summary",
      overview: "This chunk defines Alpha and Beta.",
      keyPoints: ["Alpha is introduced.", "Beta is defined."],
      summary: "Summarize this document chunk",
    }), (value) => {
      modelRequest = value;
    }));

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "summary-chunk",
      chunkIndex: 1,
      totalChunks: 2,
      overview: "This chunk defines Alpha and Beta.",
      keyPoints: ["Alpha is introduced.", "Beta is defined."],
    });
    const payload = modelRequest?.messages.at(-1)?.content || "";
    assert.ok(payload.includes('"chunkIndex":1'));
    assert.ok(payload.includes('"documentStructure"'));
    assert.equal(payload.includes('"sourceKey"'), false);
  });

  it("normalizes harmless compatible-gateway differences in a chunk summary", async () => {
    const request = createSummaryChunkRequest();
    const provider = new GatewayAiProvider(modelReturning(
      `Here is the requested JSON:\n${JSON.stringify({
        overview: "This chunk defines Alpha and Beta.",
        key_points: [
          "Alpha is introduced.",
          "Beta is defined.",
          ...Array.from({ length: 11 }, (_, index) => `Extra point ${index + 1}.`),
        ],
        providerTrace: "ignored",
      })}\nEnd of response.`,
    ));

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "summary-chunk",
      chunkIndex: 1,
      totalChunks: 2,
      overview: "This chunk defines Alpha and Beta.",
      keyPoints: [
        "Alpha is introduced.",
        "Beta is defined.",
        ...Array.from({ length: 10 }, (_, index) => `Extra point ${index + 1}.`),
      ],
    });
  });

  it("normalizes an English heading-and-bullet chunk response", async () => {
    const request = createSummaryChunkRequest();
    const provider = new GatewayAiProvider(modelReturning(`Content Summary
Overview: This chunk governs registration and ownership.
Key Points:
- Registration is mandatory.
- Ownership changes must be recorded.`));

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "summary-chunk",
      chunkIndex: 1,
      totalChunks: 2,
      overview: "This chunk governs registration and ownership.",
      keyPoints: [
        "Registration is mandatory.",
        "Ownership changes must be recorded.",
      ],
    });
  });

  it("repairs malformed chunk-summary JSON once instead of surfacing a 502", async () => {
    const request = createSummaryChunkRequest();
    const calls: ChatModelRequest[] = [];
    const outputs = [
      "I cannot provide JSON for this chunk.",
      JSON.stringify({
        kind: "document_summary",
        overview: "This repaired chunk defines Alpha.",
        keyPoints: ["Alpha is introduced."],
      }),
    ];
    const provider = new GatewayAiProvider({
      async complete(value) {
        calls.push(value);
        return { content: outputs[calls.length - 1]! };
      },
    });

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "summary-chunk",
      chunkIndex: 1,
      totalChunks: 2,
      overview: "This repaired chunk defines Alpha.",
      keyPoints: ["Alpha is introduced."],
    });
    assert.equal(calls.length, 2);
    assert.ok(calls[1]?.messages.at(-1)?.content.includes(
      '"correctionRequired":"summary-output-must-match-json-contract"',
    ));
  });

  it("returns a chunk-specific message when both summary outputs are malformed", async () => {
    const request = createSummaryChunkRequest();
    let callCount = 0;
    const provider = new GatewayAiProvider({
      async complete() {
        callCount += 1;
        return { content: "not-json" };
      },
    });

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "message",
      message: "第 1/2 个文档分块没有返回有效摘要，请重试。",
    });
    assert.equal(callCount, 2);
  });

  it("reduces all ordered chunk summaries into the final trusted proposal", async () => {
    const request = createSummaryReduceRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "document_summary",
      title: "Content Summary",
      overview: "The document defines its scope and states the result.",
      keyPoints: ["Alpha defines the scope.", "Beta controls the outcome."],
      summary: "Generate the document summary",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") return;
    assert.equal(result.proposal.operations[0]?.type, "upsert_summary");
    const payload = modelRequest?.messages.at(-1)?.content || "";
    assert.ok(payload.includes('"documentSummaryParts"'));
    assert.ok(payload.includes("The first part defines the scope."));
    assert.ok(payload.includes("The second part states the result."));
  });

  it("binds a complete-document summary to the fixed summary template", async () => {
    const request = createDocumentStructureRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "document_summary",
      title: "Case Summary",
      overview: "This document introduces Alpha and Beta.",
      keyPoints: ["Alpha is the first part.", "Beta has a longer explanation."],
      summary: "Generate the document summary",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.deepEqual(result.proposal.operations[0], {
      operationId: result.proposal.operations[0]?.operationId,
      type: "upsert_summary",
      templateId: "document-summary-v1",
      value: {
        title: "Content Summary",
        overview: "This document introduces Alpha and Beta.",
        keyPoints: ["Alpha is the first part.", "Beta has a longer explanation."],
      },
    });
    const modelPayload = modelRequest?.messages.at(-1)?.content || "";
    assert.ok(modelPayload.includes('"version":"semantic-blocks/v1"'));
    assert.ok(modelPayload.includes('"sectionPath":["block-1"]'));
    assert.equal(modelPayload.includes('"documentCandidates"'), false);
  });

  it("rejects a summary when the semantic document structure is truncated", async () => {
    const request = createDocumentStructureRequest();
    request.context.documentStructure!.truncated = true;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "document_summary",
      title: "Content Summary",
      overview: "This summary is incomplete.",
      keyPoints: ["Only part of the document was available."],
      summary: "Generate the document summary",
    })));

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "message",
      message: "生成全文摘要需要完整、未裁剪的文档上下文，本次未生成部分摘要。",
    });
  });

  it("repairs a non-English document summary before creating a proposal", async () => {
    const request = createDocumentStructureRequest();
    const calls: ChatModelRequest[] = [];
    const outputs = [
      {
        kind: "document_summary",
        title: "内容摘要",
        overview: "这是中文概述。",
        keyPoints: ["这是中文要点。"],
        summary: "生成摘要",
      },
      {
        kind: "document_summary",
        title: "Content Summary",
        overview: "This is the English overview.",
        keyPoints: ["This is an English key point."],
        summary: "Generate the document summary",
      },
    ];
    const provider = new GatewayAiProvider({
      async complete(value) {
        calls.push(value);
        return { content: JSON.stringify(outputs[calls.length - 1]) };
      },
    });

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(calls.length, 2);
    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    const operation = result.proposal.operations[0];
    assert.equal(operation?.type, "upsert_summary");
    assert.deepEqual(operation?.type === "upsert_summary" ? operation.value : undefined, {
      title: "Content Summary",
      overview: "This is the English overview.",
      keyPoints: ["This is an English key point."],
    });
    assert.ok(calls[1]?.messages.at(-1)?.content.includes(
      '"correctionRequired":"summary-must-be-english"',
    ));
  });

  it("preprocesses selection versus document scope without creating an edit", async () => {
    const request = createRequest();
    request.requestMode = "scope-resolution";
    request.instruction = "帮我把全文的 Law Commission 的段落都加粗";
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      scope: "document",
      summary: "用户明确要求处理全文中的匹配段落",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.deepEqual(result, {
      kind: "scope-resolution",
      scope: "document",
      summary: "用户明确要求处理全文中的匹配段落",
    });
    const systemMessage = modelRequest?.messages.find(
      (message) => message.role === "system",
    )?.content;
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(systemMessage?.includes("scope preprocessor"));
    assert.ok(systemMessage?.includes("negation"));
    assert.ok(userMessage?.includes('"selectionKind":"text"'));
    assert.ok(userMessage?.includes('"selectedText":"Beta"'));
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("preprocesses no-selection requests before loading document context", async () => {
    const request = createRequest();
    request.requestMode = "scope-resolution";
    request.instruction = "test";
    request.context.selection = { kind: "none" };
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      scope: "selection",
      summary: "This test message does not require document context.",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.deepEqual(result, {
      kind: "scope-resolution",
      scope: "selection",
      summary: "This test message does not require document context.",
    });
    const systemMessage = modelRequest?.messages.find(
      (message) => message.role === "system",
    )?.content;
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(systemMessage?.includes('selectionKind is "none"'));
    assert.ok(systemMessage?.includes("test messages"));
    assert.ok(systemMessage?.includes("exact literal replacement"));
    assert.ok(userMessage?.includes('"selectionKind":"none"'));
  });

  it("builds a trusted math proposal without exposing source coordinates", async () => {
    const request = createMathRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "set_math_latex",
      latex: "x^3",
      summary: "Correct the selected formula",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.deepEqual(
      operationTarget(result.proposal.operations[0]),
      request.context.selection.kind === "math"
        ? request.context.selection.target
        : undefined,
    );
    assert.equal(result.proposal.operations[0]?.type, "set_math_latex");
    assert.equal(result.proposal.operations[0]?.value, "x^3");
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"selectionKind":"math"'));
    assert.ok(userMessage?.includes('"latex":"x^2"'));
    assert.equal(userMessage?.includes("formula-1"), false);
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("resolves the first selected-scope math candidate to a trusted target", async () => {
    const request = createMathCandidateRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "set_math_candidate",
      candidateId: "math-candidate-1",
      latex: "x^3",
      summary: "Correct the first formula",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations[0]?.type, "set_math_latex");
    assert.equal(
      operationTarget(result.proposal.operations[0]).sourceKey,
      "formula-1",
    );
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"candidateId":"math-candidate-1"'));
    assert.ok(userMessage?.includes('"order":1'));
    assert.ok(userMessage?.includes('"candidateId":"math-candidate-2"'));
    assert.equal(userMessage?.includes("formula-1"), false);
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("resolves the first document math candidate without a selection", async () => {
    const request = createDocumentMathCandidateRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "set_math_candidate",
      candidateId: "math-candidate-1",
      latex: "x^3",
      summary: "修改全文第一个公式",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations[0]?.type, "set_math_latex");
    assert.equal(
      operationTarget(result.proposal.operations[0]).sourceKey,
      "formula-1",
    );
    assert.equal(result.proposal.operations[0]?.value, "x^3");
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"selectionKind":"none"'));
    assert.ok(userMessage?.includes('"mathCandidateScope":"document"'));
    assert.ok(userMessage?.includes('"candidateId":"math-candidate-1"'));
    assert.equal(userMessage?.includes("formula-1"), false);
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("resolves one text deletion and one math update as an atomic batch", async () => {
    const request = createDocumentMathCandidateRequest();
    request.instruction =
      "把全文的第一个数学公式改为 x^3，并把前面的11111去掉。";
    request.context.editCandidates = [{
      candidateId: "candidate-prefix",
      tagName: "p",
      text: "11111",
      blockText: "11111 x squared",
      target: {
        sourceKey: "text-before-formula",
        from: 0,
        to: 5,
        expectedText: "11111",
      },
    }];
    request.context.editCandidatesTruncated = false;
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "edit_batch",
      edits: [
        {
          kind: "set_math_candidate",
          candidateId: "math-candidate-1",
          latex: "x^3",
        },
        {
          kind: "replace_candidate",
          candidateId: "candidate-prefix",
          replacementText: "",
        },
      ],
      summary: "修改第一个公式并删除前置编号",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations.length, 2);
    assert.deepEqual(
      result.proposal.operations.map((operation) => operation.type),
      ["set_math_latex", "replace_text"],
    );
    const mathOperation = result.proposal.operations.find(
      (operation) => operation.type === "set_math_latex",
    );
    const textOperation = result.proposal.operations.find(
      (operation) => operation.type === "replace_text",
    );
    assert.equal(mathOperation?.target.sourceKey, "formula-1");
    assert.equal(
      textOperation?.target.sourceKey,
      "text-before-formula",
    );
    assert.equal(textOperation?.value, "");
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"candidateId":"candidate-prefix"'));
    assert.ok(userMessage?.includes('"candidateId":"math-candidate-1"'));
    assert.equal(userMessage?.includes("text-before-formula"), false);
    assert.equal(userMessage?.includes("formula-1"), false);
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("rejects an entire mixed batch when one candidate is stale", async () => {
    const request = createDocumentMathCandidateRequest();
    request.context.editCandidates = [];
    request.context.editCandidatesTruncated = false;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "edit_batch",
      edits: [
        {
          kind: "set_math_candidate",
          candidateId: "math-candidate-1",
          latex: "x^3",
        },
        {
          kind: "replace_candidate",
          candidateId: "missing-text",
          replacementText: "",
        },
      ],
      summary: "尝试组合修改",
    })));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "message");
    assert.match(result.kind === "message" ? result.message : "", /整批修改未生成/);
  });

  it("builds a proposal with trusted source coordinates from the request", async () => {
    const request = createRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(
      modelReturning(
        JSON.stringify({
          kind: "replace_selection",
          replacementText: "Gamma",
          summary: "Replace the selected term",
        }),
        (value) => {
          modelRequest = value;
        },
      ),
    );
    const signal = new AbortController().signal;

    const result = await provider.respond(request, { signal });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.requestId, request.requestId);
    assert.deepEqual(result.proposal.baseVersion, request.baseVersion);
    assert.deepEqual(
      operationTarget(result.proposal.operations[0]),
      request.context.selection.kind === "text"
        ? request.context.selection.range
        : undefined,
    );
    const operation = result.proposal.operations[0];
    assert.equal(operation?.type, "replace_text");
    assert.equal(
      operation?.type === "replace_text" ? operation.value : undefined,
      "Gamma",
    );
    assert.equal(modelRequest?.signal, signal);

    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"instruction":"Replace the selected text."'));
    assert.ok(userMessage?.includes('"selectedText":"Beta"'));
    assert.ok(userMessage?.includes('"contextScope":"surrounding"'));
    assert.ok(userMessage?.includes('"outcome":"accepted"'));
    assert.ok(userMessage?.includes('"maxCharacters":32000'));
    assert.equal(userMessage?.includes("sourceKey"), false);
    assert.equal(userMessage?.includes(request.requestId), false);
  });

  it("resolves multiple candidate formatting edits as one atomic batch", async () => {
    const request = createDocumentCandidateRequest();
    request.instruction = "把 Alpha 和 Beta 两个候选都加粗。";
    request.allowedOperations = ["replace_text", "format_selection"];
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "edit_batch",
      edits: [
        {
          kind: "format_candidate",
          candidateId: "candidate-1",
          addTags: ["b"],
          removeTags: [],
        },
        {
          kind: "format_candidate",
          candidateId: "candidate-2",
          addTags: ["b"],
          removeTags: [],
        },
      ],
      summary: "Bold both candidates",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations.length, 2);
    assert.deepEqual(
      result.proposal.operations.map((operation) => operation.type),
      ["format_selection", "format_selection"],
    );
    assert.deepEqual(
      result.proposal.operations.map((operation) => (
        operation.type === "format_selection"
          ? operation.target.sourceKey
          : undefined
      )),
      ["text-1", "text-2"],
    );
    assert.deepEqual(
      result.proposal.operations.map((operation) => (
        operation.type === "format_selection" ? operation.addTags : []
      )),
      [["b"], ["b"]],
    );
    const systemMessage = modelRequest?.messages.find(
      (message) => message.role === "system",
    )?.content;
    assert.ok(systemMessage?.includes("format_candidate"));
    assert.ok(systemMessage?.includes("A formatting batch may contain only"));
  });

  it("rewrites selected container children as separate atomic operations", async () => {
    const request = createNodeCandidateRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "edit_batch",
      edits: [
        {
          kind: "replace_candidate",
          candidateId: "candidate-1",
          replacementText: "First material fact.",
        },
        {
          kind: "replace_candidate",
          candidateId: "candidate-2",
          replacementText: "Second material fact.",
        },
      ],
      summary: "Simplify each selected material fact",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    assert.deepEqual(
      result.kind === "proposal"
        ? result.proposal.operations.map((operation) => ({
            type: operation.type,
            value: "value" in operation ? operation.value : undefined,
          }))
        : [],
      [
        { type: "replace_text", value: "First material fact." },
        { type: "replace_text", value: "Second material fact." },
      ],
    );
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"selectionKind":"node"'));
    assert.ok(userMessage?.includes('"preserveChildNodeStructure":true'));
    assert.ok(userMessage?.includes('"tagName":"li"'));
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("binds combined format additions and removals to the trusted text range", async () => {
    const cases = [
      {
        instruction: "把选中的文本加粗。",
        addTags: ["b"],
        removeTags: [],
      },
      {
        instruction: "把选中的文本加粗并设为斜体。",
        addTags: ["b", "i"],
        removeTags: [],
      },
      {
        instruction: "去掉选中文字的斜体，但保留其他格式。",
        addTags: [],
        removeTags: ["i"],
      },
      {
        instruction: "把选中的文本设为上标。",
        addTags: ["sup"],
        removeTags: ["sub"],
      },
    ] as const;

    for (const testCase of cases) {
      const request = createRequest();
      request.instruction = testCase.instruction;
      request.allowedOperations = ["format_selection"];
      let callCount = 0;
      let modelRequest: ChatModelRequest | undefined;
      const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
        kind: "format_selection",
        addTags: testCase.addTags,
        removeTags: testCase.removeTags,
        summary: "Format the selection",
      }), (value) => {
        callCount += 1;
        modelRequest = value;
      }));

      const result = await provider.respond(request, {
        signal: new AbortController().signal,
      });

      assert.equal(callCount, 1, "formatting must not trigger no-op repair");
      assert.equal(result.kind, "proposal");
      if (result.kind !== "proposal") {
        continue;
      }
      assert.deepEqual(result.proposal.operations, [{
        operationId: result.proposal.operations[0]?.operationId,
        type: "format_selection",
        target: request.context.selection.kind === "text"
          ? request.context.selection.range
          : undefined,
        addTags: [...testCase.addTags],
        removeTags: [...testCase.removeTags],
      }]);
      const systemMessage = modelRequest?.messages.find(
        (message) => message.role === "system",
      )?.content;
      assert.ok(systemMessage?.includes('bold or 加粗 -> "b"'));
      assert.ok(systemMessage?.includes('italic or 斜体 -> "i"'));
      assert.ok(systemMessage?.includes('addTags ["b","i"], removeTags []'));
      assert.ok(systemMessage?.includes('addTags [], removeTags ["i"]'));
      assert.ok(systemMessage?.includes('addTags ["sup"], removeTags ["sub"]'));
      assert.ok(systemMessage?.includes("never put Markdown formatting markers"));
      assert.ok(systemMessage?.includes("<strong>"));
    }
  });

  it("down-converts one added tag for a legacy wrap-only client", async () => {
    const request = createRequest();
    request.instruction = "把选中的文本加粗。";
    request.allowedOperations = ["wrap_selection"];
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "format_selection",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold the selection",
    })));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind === "proposal") {
      assert.deepEqual(result.proposal.operations, [{
        operationId: result.proposal.operations[0]?.operationId,
        type: "wrap_selection",
        target: request.context.selection.kind === "text"
          ? request.context.selection.range
          : undefined,
        tagName: "b",
      }]);
    }
  });

  it("asks legacy clients to upgrade for combined additions or removals", async () => {
    for (const changes of [
      { addTags: ["b", "i"], removeTags: [] },
      { addTags: [], removeTags: ["i"] },
      { addTags: ["sup"], removeTags: ["sub"] },
    ]) {
      const request = createRequest();
      request.allowedOperations = ["wrap_selection"];
      const result = await new GatewayAiProvider(modelReturning(JSON.stringify({
        kind: "format_selection",
        ...changes,
        summary: "Change selection formatting",
      }))).respond(request, {
        signal: new AbortController().signal,
      });

      assert.equal(result.kind, "message");
      if (result.kind === "message") {
        assert.match(result.message, /升级编辑器/);
      }
    }
  });

  it("normalizes noncompliant formatting markers instead of writing them as text", async () => {
    const cases = [
      {
        instruction: "Bold the selected text.",
        replacementText: "**Beta**",
        addTags: ["b"],
      },
      {
        instruction: "Bold the selected text.",
        replacementText: "<strong>Beta</strong>",
        addTags: ["b"],
      },
      {
        instruction: "Italicize the selected text.",
        replacementText: "<em>Beta</em>",
        addTags: ["i"],
      },
      {
        instruction: "Apply strikethrough to the selected text.",
        replacementText: "~~Beta~~",
        addTags: ["s"],
      },
      {
        instruction: "Bold and italicize the selected text.",
        replacementText: "***Beta***",
        addTags: ["b", "i"],
      },
      {
        instruction: "Bold and italicize the selected text.",
        replacementText: "___Beta___",
        addTags: ["b", "i"],
      },
      {
        instruction: "Bold and italicize the selected text.",
        replacementText: "<b><i>Beta</i></b>",
        addTags: ["b", "i"],
      },
    ] as const;

    for (const testCase of cases) {
      const request = createRequest();
      request.instruction = testCase.instruction;
      request.allowedOperations = ["replace_text", "format_selection"];
      const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
        kind: "replace_selection",
        replacementText: testCase.replacementText,
        summary: "Format the selected text",
      })));

      const result = await provider.respond(request, {
        signal: new AbortController().signal,
      });

      assert.equal(result.kind, "proposal");
      if (result.kind !== "proposal") {
        continue;
      }
      assert.deepEqual(result.proposal.operations, [{
        operationId: result.proposal.operations[0]?.operationId,
        type: "format_selection",
        target: request.context.selection.kind === "text"
          ? request.context.selection.range
          : undefined,
        addTags: [...testCase.addTags],
        removeTags: [],
      }]);
      assert.equal("value" in result.proposal.operations[0]!, false);
    }

    const disallowedRequest = createRequest();
    disallowedRequest.instruction = "Bold the selected text.";
    const disallowed = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_selection",
      replacementText: "**Beta**",
      summary: "Format the selected text",
    }))).respond(disallowedRequest, {
      signal: new AbortController().signal,
    });
    assert.equal(disallowed.kind, "message");

    const literalRequest = createRequest();
    literalRequest.instruction =
      "Replace the selection literally with Markdown bold markers.";
    const literal = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_selection",
      replacementText: "**Beta**",
      summary: "Insert the requested literal text",
    }))).respond(literalRequest, {
      signal: new AbortController().signal,
    });
    assert.equal(literal.kind, "proposal");
    if (literal.kind === "proposal") {
      const operation = literal.proposal.operations[0];
      assert.equal(operation?.type, "replace_text");
      assert.equal(
        operation?.type === "replace_text" ? operation.value : undefined,
        "**Beta**",
      );
    }

    for (const replacementText of [
      '<b class="unsafe">Beta</b>',
      "<script>Beta</script>",
      "<sup><sub>Beta</sub></sup>",
    ]) {
      const unsafeRequest = createRequest();
      unsafeRequest.instruction = "Bold the selected text.";
      unsafeRequest.allowedOperations = ["replace_text", "format_selection"];
      const unsafe = await new GatewayAiProvider(modelReturning(JSON.stringify({
        kind: "replace_selection",
        replacementText,
        summary: "Attempt unsupported formatting",
      }))).respond(unsafeRequest, {
        signal: new AbortController().signal,
      });
      assert.equal(unsafe.kind, "message");
    }
  });

  it("keeps generic date and text formatting requests as text replacements", async () => {
    const cases = [
      {
        instruction: "Format the selected date as 2026-08-21.",
        replacementText: "2026-08-21",
      },
      {
        instruction: "把选中的日期格式化为 2026-08-21。",
        replacementText: "2026-08-21",
      },
      {
        instruction: 'Format the selected text as "Beta, revised".',
        replacementText: "Beta, revised",
      },
      {
        instruction: "把选中的文本格式化为“Beta（修订版）”。",
        replacementText: "Beta（修订版）",
      },
    ];

    for (const testCase of cases) {
      const request = createRequest();
      request.instruction = testCase.instruction;
      request.allowedOperations = ["replace_text", "format_selection"];
      const result = await new GatewayAiProvider(modelReturning(JSON.stringify({
        kind: "replace_selection",
        replacementText: testCase.replacementText,
        summary: "Rewrite the selected text",
      }))).respond(request, {
        signal: new AbortController().signal,
      });

      assert.equal(result.kind, "proposal");
      if (result.kind === "proposal") {
        const operation = result.proposal.operations[0];
        assert.equal(operation?.type, "replace_text");
        assert.equal(
          operation?.type === "replace_text" ? operation.value : undefined,
          testCase.replacementText,
        );
      }
    }
  });

  it("repairs an unchanged formatting surrogate before producing a format proposal", async () => {
    const request = createRequest();
    request.instruction = "Bold the selected text.";
    request.allowedOperations = ["replace_text", "format_selection"];
    let callCount = 0;
    const provider = new GatewayAiProvider({
      async complete() {
        callCount += 1;
        return {
          content: JSON.stringify(callCount === 1
            ? {
                kind: "replace_selection",
                replacementText: "Beta",
                summary: "No visible change",
              }
            : {
                kind: "format_selection",
                addTags: ["b"],
                removeTags: [],
                summary: "Bold the selection",
              }),
        };
      },
    });

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(callCount, 2);
    assert.equal(result.kind, "proposal");
    if (result.kind === "proposal") {
      assert.equal(result.proposal.operations[0]?.type, "format_selection");
    }
  });

  it("does not format unsupported selections or when the operation is disallowed", async () => {
    const modelOutput = JSON.stringify({
      kind: "format_selection",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold the selection",
    });
    const disallowed = await new GatewayAiProvider(
      modelReturning(modelOutput),
    ).respond(createRequest(), {
      signal: new AbortController().signal,
    });
    assert.equal(disallowed.kind, "message");

    const multiTextRequest = createMultiTextRequest();
    multiTextRequest.allowedOperations = ["replace_selection", "format_selection"];
    const unsupportedSelection = await new GatewayAiProvider(
      modelReturning(modelOutput),
    ).respond(multiTextRequest, {
      signal: new AbortController().signal,
    });
    assert.equal(unsupportedSelection.kind, "message");
  });

  it("rejects legacy, invalid, or attributed format model output", async () => {
    const request = createRequest();
    request.allowedOperations = ["format_selection"];
    for (const output of [
      {
        kind: "wrap_selection",
        tagName: "b",
        summary: "Attempt the deprecated model shape",
      },
      {
        kind: "format_selection",
        addTags: ["script"],
        removeTags: [],
        summary: "Attempt an unsafe tag",
      },
      {
        kind: "format_selection",
        addTags: ["b"],
        removeTags: [],
        attrs: { onclick: "attack()" },
        summary: "Attempt unsafe attributes",
      },
      {
        kind: "format_selection",
        addTags: [],
        removeTags: [],
        summary: "Attempt an empty format change",
      },
      {
        kind: "format_selection",
        addTags: ["b", "b"],
        removeTags: [],
        summary: "Attempt duplicate additions",
      },
      {
        kind: "format_selection",
        addTags: [],
        removeTags: ["i", "i"],
        summary: "Attempt duplicate removals",
      },
      {
        kind: "format_selection",
        addTags: ["i"],
        removeTags: ["i"],
        summary: "Attempt conflicting changes",
      },
      {
        kind: "format_selection",
        addTags: ["sup", "sub"],
        removeTags: [],
        summary: "Attempt conflicting vertical alignment",
      },
    ]) {
      await assert.rejects(
        new GatewayAiProvider(modelReturning(JSON.stringify(output))).respond(
          request,
          { signal: new AbortController().signal },
        ),
        AiProviderOutputError,
      );
    }
  });

  it("binds a relative formula insertion to the trusted text selection", async () => {
    const request = createRequest();
    request.instruction = "Insert the formula before the selected word.";
    request.allowedOperations = ["replace_text", "insert_math"];
    const latex = "\\frac{x^2+1}{x-1}+\\sqrt{x^2+4}";
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "insert_math",
      placement: "before",
      latex,
      summary: "Insert the requested formula",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.deepEqual(result.proposal.operations[0], {
      operationId: result.proposal.operations[0]?.operationId,
      type: "insert_math",
      target: {
        anchor: request.context.selection.kind === "text"
          ? request.context.selection.range
          : undefined,
        placement: "before",
        display: "inline",
      },
      value: latex,
    });
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"selectionKind":"text"'));
    assert.ok(userMessage?.includes('"selectedText":"Beta"'));
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("accepts a fenced JSON response but still validates its schema", async () => {
    const provider = new GatewayAiProvider(
      modelReturning(
        '```json\n{"kind":"message","message":"No edit needed."}\n```',
      ),
    );
    const result = await provider.respond(createRequest(), {
      signal: new AbortController().signal,
    });
    assert.deepEqual(result, { kind: "message", message: "No edit needed." });
  });

  it("safely displays a plain-text greeting instead of surfacing a 502", async () => {
    const provider = new GatewayAiProvider(
      modelReturning("你好！有什么可以帮你处理这篇文档的吗？"),
    );

    assert.deepEqual(await provider.respond(createRequest(), {
      signal: new AbortController().signal,
    }), {
      kind: "message",
      message: "你好！有什么可以帮你处理这篇文档的吗？",
    });
  });

  it("normalizes a message-only JSON object without weakening edit validation", async () => {
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      message: "I can help edit or summarize the current document.",
      providerTrace: "ignored-for-display-only-message",
    })));

    assert.deepEqual(await provider.respond(createRequest(), {
      signal: new AbortController().signal,
    }), {
      kind: "message",
      message: "I can help edit or summarize the current document.",
    });
  });

  it("keeps trusted multi-text coordinates outside model output", async () => {
    const request = createMultiTextRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_selection",
      replacementText: "Summary",
      summary: "Shorten the selection",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations[0]?.type, "replace_selection");
    assert.deepEqual(
      operationTarget(result.proposal.operations[0]),
      request.context.selection.kind === "multi_text"
        ? request.context.selection.target
        : undefined,
    );
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"selectedText":"Alpha Beta"'));
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("creates a trusted block-range proposal without exposing coordinates", async () => {
    const request = createMultiBlockTextRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_selection",
      replacementText: "Summary",
      summary: "Merge paragraphs",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations[0]?.type, "replace_block_range");
    assert.deepEqual(
      operationTarget(result.proposal.operations[0]),
      request.context.selection.kind === "multi_block_text"
        ? request.context.selection.target
        : undefined,
    );
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"selectionKind":"multi_block_text"'));
    assert.ok(userMessage?.includes('"selectedText":"Beta\\nGamma"'));
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("turns a multiline block-range model result into a message", async () => {
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_selection",
      replacementText: "First\nSecond",
      summary: "Keep two paragraphs",
    })));

    const result = await provider.respond(createMultiBlockTextRequest(), {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "message");
  });

  it("rejects malformed or overpowered model output", async () => {
    const provider = new GatewayAiProvider(
      modelReturning(
        JSON.stringify({
          kind: "replace_selection",
          replacementText: "Gamma",
          summary: "Attempted edit",
          target: { sourceKey: "invented", from: 0, to: 100 },
        }),
      ),
    );
    await assert.rejects(
      provider.respond(createRequest(), {
        signal: new AbortController().signal,
      }),
      AiProviderOutputError,
    );
    await assert.rejects(
      new GatewayAiProvider(
        modelReturning('{"kind":"replace_selection","replacementText":'),
      ).respond(createRequest(), {
        signal: new AbortController().signal,
      }),
      AiProviderOutputError,
    );
  });

  it("resolves a model candidate id to trusted request coordinates", async () => {
    const request = createDocumentCandidateRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_candidate",
      candidateId: "candidate-2",
      replacementText: "Beta is concise.",
      summary: "Shorten the Beta definition",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    const candidate = request.context.editCandidates?.[1];
    assert.equal(result.proposal.operations[0]?.type, "replace_text");
    assert.deepEqual(
      operationTarget(result.proposal.operations[0]),
      candidate?.target,
    );
    assert.equal(result.proposal.operations[0]?.value, "Beta is concise.");
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"candidateId":"candidate-2"'));
    assert.ok(userMessage?.includes('"editableText":"Beta has a long explanation."'));
    assert.ok(userMessage?.includes('"blockText":"Definition: Beta has a long explanation."'));
    assert.equal(userMessage?.includes("sourceKey"), false);
    assert.equal(userMessage?.includes("text-2"), false);
  });

  it("repairs one candidate no-op and keeps trusted coordinates", async () => {
    const request = createDocumentCandidateRequest();
    request.instruction =
      "Find the Minister definition, change Environment to Justice, and only edit that occurrence.";
    const modelRequests: ChatModelRequest[] = [];
    const outputs = [
      {
        kind: "replace_candidate",
        candidateId: "candidate-2",
        replacementText: "Beta has a long explanation.",
        summary: "Change the requested definition",
      },
      {
        kind: "replace_candidate",
        candidateId: "candidate-2",
        replacementText: "Beta has a concise explanation.",
        summary: "Apply the requested change",
      },
    ];
    const provider = new GatewayAiProvider({
      async complete(value) {
        modelRequests.push(value);
        return {
          content: JSON.stringify(outputs[modelRequests.length - 1]),
        };
      },
    });

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(modelRequests.length, 2);
    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.deepEqual(
      operationTarget(result.proposal.operations[0]),
      request.context.editCandidates?.[1]?.target,
    );
    const operation = result.proposal.operations[0];
    assert.equal(
      operation?.type === "replace_text" ? operation.value : undefined,
      "Beta has a concise explanation.",
    );
    const repairMessage = modelRequests[1]?.messages.at(-1)?.content;
    assert.ok(repairMessage?.includes('"correctionRequired":"previous-output-is-no-op"'));
    assert.ok(repairMessage?.includes('"candidateId":"candidate-2"'));
    assert.equal(repairMessage?.includes("sourceKey"), false);
  });

  it("expands a document-wide literal replacement into every trusted match", async () => {
    const request = createBatchReplaceRequest();
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_all_text",
      matchText: "prepared by",
      replacementText: "issued by",
      summary: "Replace every prepared by occurrence",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations.length, 3);
    assert.deepEqual(
      result.proposal.operations.map((operation) => ({
        type: operation.type,
        target: operationTarget(operation),
        value: "value" in operation ? operation.value : undefined,
      })),
      [
        {
          type: "replace_text",
          target: {
            sourceKey: "text-1",
            from: 0,
            to: 11,
            expectedText: "prepared by",
          },
          value: "issued by",
        },
        {
          type: "replace_text",
          target: {
            sourceKey: "text-1",
            from: 20,
            to: 31,
            expectedText: "prepared by",
          },
          value: "issued by",
        },
        {
          type: "replace_text",
          target: {
            sourceKey: "text-2",
            from: 9,
            to: 20,
            expectedText: "prepared by",
          },
          value: "issued by",
        },
      ],
    );
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    const systemMessage = modelRequest?.messages.find(
      (message) => message.role === "system",
    )?.content;
    assert.ok(systemMessage?.includes("even when the user does not say \"all\" or \"every\""));
    assert.ok(systemMessage?.includes("documentCandidatesTruncated is authoritative"));
    assert.ok(userMessage?.includes('"directLiteralSubstitution":"all-exact-document-occurrences"'));
    assert.ok(userMessage?.includes('"explicitAllKeywordRequired":false'));
    assert.ok(userMessage?.includes('"documentCandidatesTruncated":false'));
    assert.equal(userMessage?.includes("sourceKey"), false);
    assert.equal(userMessage?.includes("text-1"), false);
  });

  it("expands document-wide literal formatting into every trusted match", async () => {
    const request = createBatchReplaceRequest();
    request.instruction = "Bold every prepared by occurrence.";
    request.allowedOperations = ["replace_text", "format_selection"];
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "format_all_text",
      matchText: "prepared by",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every prepared by occurrence",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "proposal");
    if (result.kind !== "proposal") {
      return;
    }
    assert.equal(result.proposal.operations.length, 3);
    assert.deepEqual(
      result.proposal.operations.map((operation) => ({
        type: operation.type,
        target: operationTarget(operation),
        addTags: "addTags" in operation ? operation.addTags : undefined,
        removeTags: "removeTags" in operation ? operation.removeTags : undefined,
      })),
      [
        {
          type: "format_selection",
          target: {
            sourceKey: "text-1",
            from: 0,
            to: 11,
            expectedText: "prepared by",
          },
          addTags: ["b"],
          removeTags: [],
        },
        {
          type: "format_selection",
          target: {
            sourceKey: "text-1",
            from: 20,
            to: 31,
            expectedText: "prepared by",
          },
          addTags: ["b"],
          removeTags: [],
        },
        {
          type: "format_selection",
          target: {
            sourceKey: "text-2",
            from: 9,
            to: 20,
            expectedText: "prepared by",
          },
          addTags: ["b"],
          removeTags: [],
        },
      ],
    );
    const systemMessage = modelRequest?.messages.find(
      (message) => message.role === "system",
    )?.content;
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(systemMessage?.includes("format_all_text"));
    assert.equal(userMessage?.includes("sourceKey"), false);
  });

  it("requests exhaustive literal formatting resolution for truncated candidates", async () => {
    const request = createBatchReplaceRequest();
    request.instruction = "Bold every prepared by occurrence.";
    request.allowedOperations = ["replace_text", "format_selection"];
    request.context.editCandidatesTruncated = true;
    const result = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "format_all_text",
      matchText: "prepared by",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every occurrence",
    }))).respond(request, {
      signal: new AbortController().signal,
    });

    assert.deepEqual(result, {
      kind: "literal-format-resolution",
      matchText: "prepared by",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every occurrence",
    });
  });

  it("resolves every complete text run in blocks containing a literal", async () => {
    const modelResult = JSON.stringify({
      kind: "format_all_text",
      matchText: "Law Commission",
      targetScope: "containing-blocks",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every paragraph containing Law Commission",
    });
    const initial = createBatchReplaceRequest();
    initial.instruction = "Bold every paragraph containing Law Commission.";
    initial.allowedOperations = ["replace_text", "format_selection"];
    const resolution = await new GatewayAiProvider(
      modelReturning(modelResult),
    ).respond(initial, {
      signal: new AbortController().signal,
    });
    assert.deepEqual(resolution, {
      kind: "literal-format-resolution",
      matchText: "Law Commission",
      targetScope: "containing-blocks",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every paragraph containing Law Commission",
    });

    const resolved = createBatchReplaceRequest();
    resolved.instruction = initial.instruction;
    resolved.allowedOperations = initial.allowedOperations;
    resolved.context.editCandidates = resolved.context.editCandidates?.slice(0, 2);
    resolved.context.editCandidatesCompleteForLiteralFormatting = {
      matchText: "Law Commission",
      targetScope: "containing-blocks",
      addTags: ["b"],
      removeTags: [],
    };
    const proposal = await new GatewayAiProvider(
      modelReturning(modelResult),
    ).respond(resolved, {
      signal: new AbortController().signal,
    });

    assert.equal(proposal.kind, "proposal");
    if (proposal.kind !== "proposal") {
      return;
    }
    assert.equal(proposal.proposal.operations.length, 2);
    assert.deepEqual(
      proposal.proposal.operations.map(operationTarget),
      resolved.context.editCandidates?.map((candidate) => candidate.target),
    );
    assert.ok(proposal.proposal.operations.every(
      (operation) => operation.type === "format_selection",
    ));
  });

  it("requests exhaustive literal resolution for truncated document candidates", async () => {
    const modelResult = JSON.stringify({
      kind: "replace_all_text",
      matchText: "prepared by",
      replacementText: "issued by",
      summary: "Replace every occurrence",
    });
    const truncatedRequest = createBatchReplaceRequest();
    truncatedRequest.context.editCandidatesTruncated = true;
    const truncated = await new GatewayAiProvider(
      modelReturning(modelResult),
    ).respond(truncatedRequest, {
      signal: new AbortController().signal,
    });
    assert.deepEqual(truncated, {
      kind: "literal-resolution",
      matchText: "prepared by",
      replacementText: "issued by",
      summary: "Replace every occurrence",
    });

    const scopedRequest = createBatchReplaceRequest();
    scopedRequest.contextScope = "surrounding";
    const scoped = await new GatewayAiProvider(
      modelReturning(modelResult),
    ).respond(scopedRequest, {
      signal: new AbortController().signal,
    });
    assert.equal(scoped.kind, "message");
  });

  it("binds an exhaustive candidate subset to its resolved literal", async () => {
    const request = createBatchReplaceRequest();
    request.context.editCandidatesCompleteForLiteral = {
      matchText: "prepared by",
      replacementText: "issued by",
    };
    const result = await new GatewayAiProvider(
      modelReturning(JSON.stringify({
        kind: "replace_all_text",
        matchText: "by",
        replacementText: "using",
        summary: "Replace a different literal",
      })),
    ).respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "message");
    assert.match(result.message, /修改.*不一致/);

    const changedReplacement = await new GatewayAiProvider(
      modelReturning(JSON.stringify({
        kind: "replace_all_text",
        matchText: "prepared by",
        replacementText: "using",
        summary: "Change the replacement",
      })),
    ).respond(request, {
      signal: new AbortController().signal,
    });
    assert.equal(changedReplacement.kind, "message");
    assert.match(changedReplacement.message, /修改.*不一致/);

    const partial = await new GatewayAiProvider(
      modelReturning(JSON.stringify({
        kind: "replace_candidate",
        candidateId: "candidate-1",
        replacementText: "issued by finance",
        summary: "Replace only one candidate",
      })),
    ).respond(request, {
      signal: new AbortController().signal,
    });
    assert.equal(partial.kind, "message");
    assert.match(partial.message, /修改.*不一致/);
  });

  it("binds an exhaustive candidate subset to its resolved literal formatting", async () => {
    const request = createBatchReplaceRequest();
    request.instruction = "Bold every prepared by occurrence.";
    request.allowedOperations = ["replace_text", "format_selection"];
    request.context.editCandidatesCompleteForLiteralFormatting = {
      matchText: "prepared by",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
    };
    let modelRequest: ChatModelRequest | undefined;
    const valid = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "format_all_text",
      matchText: "prepared by",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
      summary: "Bold every occurrence",
    }), (value) => {
      modelRequest = value;
    })).respond(request, {
      signal: new AbortController().signal,
    });
    assert.equal(valid.kind, "proposal");
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes(
      '"documentCandidatesCompleteForLiteralFormatting":{"matchText":"prepared by","targetScope":"matches","addTags":["b"],"removeTags":[]}',
    ));

    const changed = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "format_all_text",
      matchText: "prepared by",
      targetScope: "matches",
      addTags: ["i"],
      removeTags: [],
      summary: "Italicize instead",
    }))).respond(request, {
      signal: new AbortController().signal,
    });
    assert.equal(changed.kind, "message");
    assert.match(changed.message, /格式修改.*不一致/);
  });

  it("rejects no-op, missing, and over-limit batch replacements", async () => {
    const request = createBatchReplaceRequest();
    const noOp = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_all_text",
      matchText: "prepared by",
      replacementText: "prepared by",
      summary: "No change",
    }))).respond(request, { signal: new AbortController().signal });
    assert.equal(noOp.kind, "message");

    const missing = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_all_text",
      matchText: "not present",
      replacementText: "changed",
      summary: "Missing text",
    }))).respond(request, { signal: new AbortController().signal });
    assert.equal(missing.kind, "message");

    const overLimit = createBatchReplaceRequest();
    const repeated = Array.from({ length: 101 }, () => "x").join(" ");
    overLimit.context.editCandidates = [{
      candidateId: "candidate-many",
      tagName: "p",
      text: repeated,
      target: {
        sourceKey: "text-many",
        from: 0,
        to: repeated.length,
        expectedText: repeated,
      },
    }];
    overLimit.context.budget = {
      ...overLimit.context.budget!,
      usedContentCharacters: repeated.length,
    };
    const tooMany = await new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_all_text",
      matchText: "x",
      replacementText: "y",
      summary: "Replace every x",
    }))).respond(overLimit, { signal: new AbortController().signal });
    assert.equal(tooMany.kind, "message");
  });

  it("does not call the model when no selection or document candidates exist", async () => {
    const request = createRequest();
    request.context.selection = { kind: "none" };
    let called = false;
    const provider = new GatewayAiProvider({
      async complete() {
        called = true;
        return { content: "{}" };
      },
    });

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(called, false);
    assert.equal(result.kind, "message");
  });

  it("allows a preprocessed instruction-only request without document candidates", async () => {
    const request = createRequest();
    request.requestMode = "edit";
    request.contextScope = "full-document";
    request.context.selection = { kind: "none" };
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "message",
      message: "The assistant is ready.",
    })));

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "message",
      message: "The assistant is ready.",
    });
  });

  it("resolves an exact literal after preprocessing without semantic retrieval", async () => {
    const request = createRequest();
    request.requestMode = "edit";
    request.contextScope = "full-document";
    request.context.selection = { kind: "none" };
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_all_text",
      matchText: "old wording",
      replacementText: "new wording",
      summary: "Replace the exact wording",
    })));

    assert.deepEqual(await provider.respond(request, {
      signal: new AbortController().signal,
    }), {
      kind: "literal-resolution",
      matchText: "old wording",
      replacementText: "new wording",
      summary: "Replace the exact wording",
    });
  });

  it("does not generate a proposal for an unknown or ambiguous candidate", async () => {
    const unknownProvider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_candidate",
      candidateId: "candidate-999",
      replacementText: "Changed",
      summary: "Change an unknown candidate",
    })));
    const unknown = await unknownProvider.respond(createDocumentCandidateRequest(), {
      signal: new AbortController().signal,
    });
    assert.equal(unknown.kind, "message");

    const ambiguousProvider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "message",
      message: "There are multiple matching paragraphs; please identify one.",
    })));
    const ambiguous = await ambiguousProvider.respond(
      createDocumentCandidateRequest(),
      { signal: new AbortController().signal },
    );
    assert.equal(ambiguous.kind, "message");
  });

  it("keeps a non-empty selection as the hard target", async () => {
    const request = createRequest();
    request.context.editCandidates = createDocumentCandidateRequest()
      .context.editCandidates;
    let modelRequest: ChatModelRequest | undefined;
    const provider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_candidate",
      candidateId: "candidate-2",
      replacementText: "Changed outside the selection",
      summary: "Attempt another target",
    }), (value) => {
      modelRequest = value;
    }));

    const result = await provider.respond(request, {
      signal: new AbortController().signal,
    });

    assert.equal(result.kind, "message");
    const userMessage = modelRequest?.messages.find(
      (message) => message.role === "user",
    )?.content;
    assert.ok(userMessage?.includes('"documentCandidates"'));
    assert.equal(userMessage?.includes("sourceKey"), false);

    const batchProvider = new GatewayAiProvider(modelReturning(JSON.stringify({
      kind: "replace_all_text",
      matchText: "Beta",
      replacementText: "Changed everywhere",
      summary: "Attempt a batch edit outside the selection",
    })));
    const batchResult = await batchProvider.respond(request, {
      signal: new AbortController().signal,
    });
    assert.equal(batchResult.kind, "message");
  });

  it("turns a no-op replacement into a normal assistant message", async () => {
    let callCount = 0;
    const provider = new GatewayAiProvider(
      modelReturning(
        JSON.stringify({
          kind: "replace_selection",
          replacementText: "Beta",
          summary: "No change",
        }),
        () => {
          callCount += 1;
        },
      ),
    );
    const result = await provider.respond(createRequest(), {
      signal: new AbortController().signal,
    });
    assert.equal(result.kind, "message");
    assert.equal(callCount, 2);
  });
});
