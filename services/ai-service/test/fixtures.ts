import type {
  AiEditProposal,
  AiEditRequest,
} from "../src/protocol/lunar-ai-edit-v1.js";

export function createRequest(): AiEditRequest {
  return {
    protocolVersion: "lunar-ai-edit/v1",
    offsetUnit: "utf16-code-unit",
    requestId: "request-1",
    conversationId: "conversation-1",
    documentId: "document-1",
    baseVersion: { generation: 2, revision: 7 },
    instruction: "Replace the selected text.",
    allowedOperations: ["replace_text"],
    contextScope: "surrounding",
    conversation: {
      exchanges: [
        {
          instruction: "Use concise legal wording.",
          response: "Shortened the selected wording.",
          outcome: "accepted",
        },
      ],
      truncated: false,
    },
    context: {
      selection: {
        kind: "text",
        range: {
          sourceKey: "text-1",
          from: 0,
          to: 4,
          expectedText: "Beta",
        },
      },
      focusNode: {
        sourceKey: "paragraph-1",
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
  };
}

export function createProposal(
  request: AiEditRequest,
  overrides: Partial<AiEditProposal> = {},
): AiEditProposal {
  return {
    protocolVersion: "lunar-ai-edit/v1",
    offsetUnit: "utf16-code-unit",
    requestId: request.requestId,
    proposalId: "proposal-1",
    baseVersion: request.baseVersion,
    summary: "Replace Beta with Gamma",
    operations: [
      {
        operationId: "operation-1",
        type: "replace_text",
        target: {
          sourceKey: "text-1",
          from: 0,
          to: 4,
          expectedText: "Beta",
        },
        value: "Gamma",
      },
    ],
    ...overrides,
  };
}

export function createMultiTextRequest(): AiEditRequest {
  const request = createRequest();
  request.allowedOperations = ["replace_selection"];
  request.context.selection = {
    kind: "multi_text",
    target: {
      sourceUnitKey: "paragraph-1",
      ranges: [
        {
          sourceKey: "text-1",
          from: 0,
          to: 6,
          expectedText: "Alpha ",
        },
        {
          sourceKey: "text-2",
          from: 0,
          to: 4,
          expectedText: "Beta",
        },
      ],
      expectedText: "Alpha Beta",
    },
  };
  return request;
}

export function createDocumentCandidateRequest(): AiEditRequest {
  const request = createRequest();
  request.instruction = "Shorten the paragraph about Beta.";
  request.allowedOperations = ["replace_text"];
  request.contextScope = "full-document";
  request.context.selection = { kind: "none" };
  request.context.editCandidates = [
    {
      candidateId: "candidate-1",
      tagName: "p",
      text: "Alpha",
      target: {
        sourceKey: "text-1",
        from: 0,
        to: 5,
        expectedText: "Alpha",
      },
    },
    {
      candidateId: "candidate-2",
      tagName: "p",
      text: "Beta has a long explanation.",
      blockText: "Definition: Beta has a long explanation.",
      target: {
        sourceKey: "text-2",
        from: 0,
        to: 28,
        expectedText: "Beta has a long explanation.",
      },
    },
  ];
  request.context.editCandidatesTruncated = false;
  request.context.budget = {
    ...request.context.budget!,
    usedContentCharacters: 84,
  };
  return request;
}

export function createNodeCandidateRequest(): AiEditRequest {
  const request = createDocumentCandidateRequest();
  request.instruction = "Simplify each fact in the selected node.";
  request.contextScope = "surrounding";
  request.context.selection = {
    kind: "node",
    sourceKey: "material-facts",
    expectedKind: "element",
    expectedTagName: "div",
  };
  request.context.focusNode = {
    sourceKey: "material-facts",
    kind: "element",
    tagName: "div",
    text: "First material fact. Second material fact.",
  };
  request.context.editCandidates = [
    {
      candidateId: "candidate-1",
      tagName: "li",
      text: "First material fact has a long explanation.",
      target: {
        sourceKey: "text-1",
        from: 0,
        to: 43,
        expectedText: "First material fact has a long explanation.",
      },
    },
    {
      candidateId: "candidate-2",
      tagName: "li",
      text: "Second material fact has another long explanation.",
      target: {
        sourceKey: "text-2",
        from: 0,
        to: 50,
        expectedText: "Second material fact has another long explanation.",
      },
    },
  ];
  request.context.editCandidatesTruncated = false;
  return request;
}

export function createDocumentStructureRequest(): AiEditRequest {
  const request = createRequest();
  request.instruction = "Generate an English summary of the complete document.";
  request.allowedOperations = ["upsert_summary"];
  request.contextScope = "full-document";
  request.context.selection = { kind: "none" };
  delete request.context.focusNode;
  request.context.documentStructure = {
    version: "semantic-blocks/v1",
    blocks: [
      {
        blockId: "block-1",
        kind: "heading",
        tagName: "h1",
        text: "Contract",
        level: 1,
      },
      {
        blockId: "block-2",
        kind: "paragraph",
        tagName: "p",
        sectionPath: ["block-1"],
        text: "Alpha and Beta are defined terms.",
      },
    ],
    truncated: false,
  };
  request.context.budget = {
    maxContentCharacters: 100_000,
    usedContentCharacters: 41,
    truncated: false,
    omittedNearbyNodeCount: 0,
    truncatedSourceKeys: [],
  };
  return request;
}

export function createSummaryChunkRequest(): AiEditRequest {
  const request = createDocumentStructureRequest();
  request.requestMode = "summary-chunk";
  request.summaryChunk = { chunkIndex: 1, totalChunks: 2 };
  return request;
}

export function createSummaryReduceRequest(): AiEditRequest {
  const request = createDocumentStructureRequest();
  request.requestMode = "summary-reduce";
  delete request.context.documentStructure;
  request.context.documentSummaryParts = [
    {
      chunkIndex: 1,
      totalChunks: 2,
      overview: "The first part defines the scope.",
      keyPoints: ["Alpha is defined."],
    },
    {
      chunkIndex: 2,
      totalChunks: 2,
      overview: "The second part states the result.",
      keyPoints: ["Beta controls the final outcome."],
    },
  ];
  request.context.budget = {
    maxContentCharacters: 100_000,
    usedContentCharacters: 121,
    truncated: false,
    omittedNearbyNodeCount: 0,
    truncatedSourceKeys: [],
  };
  return request;
}

export function createBatchReplaceRequest(): AiEditRequest {
  const request = createDocumentCandidateRequest();
  const first = "prepared by one and prepared by two";
  const second = "This was prepared by the Commission";
  request.instruction = "Replace prepared by with issued by.";
  request.context.editCandidates = [
    {
      candidateId: "candidate-1",
      tagName: "p",
      text: first,
      target: {
        sourceKey: "text-1",
        from: 0,
        to: first.length,
        expectedText: first,
      },
    },
    {
      candidateId: "candidate-2",
      tagName: "p",
      text: second,
      target: {
        sourceKey: "text-2",
        from: 0,
        to: second.length,
        expectedText: second,
      },
    },
    {
      candidateId: "candidate-3",
      tagName: "p",
      text: "Unrelated text",
      target: {
        sourceKey: "text-3",
        from: 0,
        to: 14,
        expectedText: "Unrelated text",
      },
    },
  ];
  request.context.editCandidatesTruncated = false;
  request.context.budget = {
    ...request.context.budget!,
    usedContentCharacters: first.length + second.length + 14,
  };
  return request;
}

export function createMultiBlockTextRequest(): AiEditRequest {
  const request = createRequest();
  request.allowedOperations = ["replace_block_range"];
  request.context.selection = {
    kind: "multi_block_text",
    target: {
      parentSourceKey: "section-1",
      sourceUnitKeys: ["paragraph-1", "paragraph-2"],
      start: {
        sourceKey: "text-1",
        from: 6,
        to: 10,
        expectedText: "Beta",
      },
      end: {
        sourceKey: "text-2",
        from: 0,
        to: 5,
        expectedText: "Gamma",
      },
      expectedText: "Beta\nGamma",
    },
  };
  return request;
}

export function createMathRequest(): AiEditRequest {
  const request = createRequest();
  request.instruction = "Correct the selected formula.";
  request.allowedOperations = ["set_math_latex"];
  request.context.selection = {
    kind: "math",
    target: {
      sourceKey: "formula-1",
      expectedTagName: "span",
      expectedDisplay: "inline",
      expectedLatex: "x^2",
    },
  };
  return request;
}

export function createMathCandidateRequest(): AiEditRequest {
  const request = createMultiTextRequest();
  request.instruction = "Correct the first math in the selection.";
  request.allowedOperations = ["replace_selection", "set_math_latex"];
  request.context.mathEditCandidates = [
    {
      candidateId: "math-candidate-1",
      display: "inline",
      latex: "x^2",
      target: {
        sourceKey: "formula-1",
        expectedTagName: "span",
        expectedDisplay: "inline",
        expectedLatex: "x^2",
      },
    },
    {
      candidateId: "math-candidate-2",
      display: "inline",
      latex: "y^2",
      target: {
        sourceKey: "formula-2",
        expectedTagName: "span",
        expectedDisplay: "inline",
        expectedLatex: "y^2",
      },
    },
  ];
  return request;
}

export function createDocumentMathCandidateRequest(): AiEditRequest {
  const request = createMathCandidateRequest();
  request.instruction = "把全文第一个数学公式改为 x^3。";
  request.contextScope = "full-document";
  request.context.selection = { kind: "none" };
  request.context.mathEditCandidatesTruncated = false;
  request.allowedOperations = ["replace_text", "set_math_latex"];
  return request;
}
