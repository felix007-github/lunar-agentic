import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join, parse, resolve } from "node:path";
import { describe, it } from "node:test";
import {
  AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS,
  AI_EDIT_PROTOCOL_VERSION,
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
  AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
  AI_DOCUMENT_STRUCTURE_VERSION,
  AI_MAX_CONVERSATION_CONTENT_CHARACTERS,
  AI_MAX_CONVERSATION_EXCHANGES,
  AI_MAX_EDIT_OPERATIONS,
  AI_SUMMARY_CHUNK_CONTENT_CHARACTERS,
  AI_TEXT_OFFSET_UNIT,
  aiEditProposalSchema,
  aiEditRequestSchema,
  createAiTransportResponse,
} from "../src/protocol/lunar-ai-edit-v1.js";
import {
  createDocumentMathCandidateRequest,
  createDocumentCandidateRequest,
  createDocumentStructureRequest,
  createProposal,
  createRequest,
  createSummaryChunkRequest,
  createSummaryReduceRequest,
} from "./fixtures.js";

function findContractFile(...segments: string[]) {
  let directory = resolve(process.cwd());
  const root = parse(directory).root;
  while (directory !== root) {
    const candidate = join(
      directory,
      "contracts",
      "lunar-ai-edit-v1",
      ...segments,
    );
    try {
      return JSON.parse(readFileSync(candidate, "utf8")) as unknown;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") {
        throw error;
      }
    }
    directory = dirname(directory);
  }
  throw new Error("Unable to locate contracts/lunar-ai-edit-v1.");
}

describe("lunar-ai-edit/v1 validation", () => {
  it("matches the repository protocol contract and shared fixtures", () => {
    const contract = findContractFile("contract.json") as {
      protocolVersion: string;
      offsetUnit: string;
      allowedOperations: string[];
      maxEditOperations: number;
      maxDocumentEditCandidates: number;
      documentStructureVersion: string;
      maxDocumentStructureBlocks: number;
      requestModes: string[];
      maxDocumentSummaryChunks: number;
      summaryChunkContentCharacters: number;
      contextScopes: string[];
      defaultContextContentCharacters: number;
      maxContextContentCharacters: number;
      maxConversationExchanges: number;
      maxConversationContentCharacters: number;
    };
    const request = findContractFile(
      "fixtures",
      "replace-text-request.json",
    );
    const proposal = findContractFile(
      "fixtures",
      "replace-text-proposal.json",
    );
    const multiTextRequest = findContractFile(
      "fixtures",
      "replace-selection-request.json",
    );
    const multiTextProposal = findContractFile(
      "fixtures",
      "replace-selection-proposal.json",
    );
    const multiBlockRequest = findContractFile(
      "fixtures",
      "replace-block-range-request.json",
    );
    const multiBlockProposal = findContractFile(
      "fixtures",
      "replace-block-range-proposal.json",
    );
    const candidateRequest = findContractFile(
      "fixtures",
      "replace-candidate-request.json",
    );
    const mathRequest = findContractFile(
      "fixtures",
      "set-math-latex-request.json",
    );
    const mathProposal = findContractFile(
      "fixtures",
      "set-math-latex-proposal.json",
    );
    const insertMathRequest = findContractFile(
      "fixtures",
      "insert-math-request.json",
    );
    const insertMathProposal = findContractFile(
      "fixtures",
      "insert-math-proposal.json",
    );
    const summaryRequest = findContractFile(
      "fixtures",
      "upsert-summary-request.json",
    );
    const summaryProposal = findContractFile(
      "fixtures",
      "upsert-summary-proposal.json",
    );
    const formatSelectionRequest = findContractFile(
      "fixtures",
      "format-selection-request.json",
    );
    const formatSelectionProposal = findContractFile(
      "fixtures",
      "format-selection-proposal.json",
    );
    const wrapSelectionRequest = findContractFile(
      "fixtures",
      "wrap-selection-request.json",
    );
    const wrapSelectionProposal = findContractFile(
      "fixtures",
      "wrap-selection-proposal.json",
    );

    assert.equal(AI_EDIT_PROTOCOL_VERSION, contract.protocolVersion);
    assert.equal(AI_TEXT_OFFSET_UNIT, contract.offsetUnit);
    assert.equal(AI_MAX_EDIT_OPERATIONS, contract.maxEditOperations);
    assert.equal(
      AI_MAX_DOCUMENT_EDIT_CANDIDATES,
      contract.maxDocumentEditCandidates,
    );
    assert.equal(
      AI_DOCUMENT_STRUCTURE_VERSION,
      contract.documentStructureVersion,
    );
    assert.equal(
      AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
      contract.maxDocumentStructureBlocks,
    );
    assert.deepEqual(contract.requestModes, [
      "edit",
      "scope-resolution",
      "summary-chunk",
      "summary-reduce",
    ]);
    assert.equal(
      AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
      contract.maxDocumentSummaryChunks,
    );
    assert.equal(
      AI_SUMMARY_CHUNK_CONTENT_CHARACTERS,
      contract.summaryChunkContentCharacters,
    );
    assert.deepEqual(contract.allowedOperations, [
      "replace_text",
      "wrap_selection",
      "format_selection",
      "replace_selection",
      "replace_block_range",
      "set_math_latex",
      "insert_math",
      "upsert_summary",
    ]);
    assert.deepEqual(contract.contextScopes, [
      "focused-block",
      "surrounding",
      "document-outline",
      "full-document",
    ]);
    assert.equal(
      AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS,
      contract.defaultContextContentCharacters,
    );
    assert.equal(
      AI_MAX_CONTEXT_CONTENT_CHARACTERS,
      contract.maxContextContentCharacters,
    );
    assert.equal(
      AI_MAX_CONVERSATION_EXCHANGES,
      contract.maxConversationExchanges,
    );
    assert.equal(
      AI_MAX_CONVERSATION_CONTENT_CHARACTERS,
      contract.maxConversationContentCharacters,
    );
    assert.deepEqual(aiEditRequestSchema.parse(request), request);
    assert.deepEqual(aiEditProposalSchema.parse(proposal), proposal);
    assert.deepEqual(aiEditRequestSchema.parse(summaryRequest), summaryRequest);
    assert.deepEqual(aiEditProposalSchema.parse(summaryProposal), summaryProposal);
    assert.deepEqual(
      aiEditRequestSchema.parse(multiTextRequest),
      multiTextRequest,
    );
    assert.deepEqual(
      aiEditProposalSchema.parse(multiTextProposal),
      multiTextProposal,
    );
    assert.deepEqual(
      aiEditRequestSchema.parse(multiBlockRequest),
      multiBlockRequest,
    );
    assert.deepEqual(
      aiEditProposalSchema.parse(multiBlockProposal),
      multiBlockProposal,
    );
    assert.deepEqual(
      aiEditRequestSchema.parse(candidateRequest),
      candidateRequest,
    );
    assert.deepEqual(aiEditRequestSchema.parse(mathRequest), mathRequest);
    assert.deepEqual(aiEditProposalSchema.parse(mathProposal), mathProposal);
    assert.deepEqual(
      aiEditRequestSchema.parse(insertMathRequest),
      insertMathRequest,
    );
    assert.deepEqual(
      aiEditProposalSchema.parse(insertMathProposal),
      insertMathProposal,
    );
    assert.deepEqual(
      aiEditRequestSchema.parse(formatSelectionRequest),
      formatSelectionRequest,
    );
    assert.deepEqual(
      aiEditProposalSchema.parse(formatSelectionProposal),
      formatSelectionProposal,
    );
    assert.deepEqual(
      aiEditRequestSchema.parse(wrapSelectionRequest),
      wrapSelectionRequest,
    );
    assert.deepEqual(
      aiEditProposalSchema.parse(wrapSelectionProposal),
      wrapSelectionProposal,
    );
  });

  it("validates ordered map and reduce summary requests", () => {
    const chunkRequest = createSummaryChunkRequest();
    const reduceRequest = createSummaryReduceRequest();
    assert.deepEqual(aiEditRequestSchema.parse(chunkRequest), chunkRequest);
    assert.deepEqual(aiEditRequestSchema.parse(reduceRequest), reduceRequest);

    const missingChunkMetadata = structuredClone(chunkRequest);
    delete missingChunkMetadata.summaryChunk;
    assert.equal(aiEditRequestSchema.safeParse(missingChunkMetadata).success, false);

    const incompleteReduce = structuredClone(reduceRequest);
    incompleteReduce.context.documentSummaryParts!.pop();
    assert.equal(aiEditRequestSchema.safeParse(incompleteReduce).success, false);

    assert.deepEqual(createAiTransportResponse(chunkRequest, {
      kind: "summary-chunk",
      chunkIndex: 1,
      totalChunks: 2,
      overview: "The first chunk defines the scope.",
      keyPoints: ["Alpha is defined."],
    }), {
      kind: "summary-chunk",
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: chunkRequest.requestId,
      chunkIndex: 1,
      totalChunks: 2,
      overview: "The first chunk defines the scope.",
      keyPoints: ["Alpha is defined."],
    });
  });

  it("rejects multiline and duplicate-key block-range operations", () => {
    const proposal = findContractFile(
      "fixtures",
      "replace-block-range-proposal.json",
    ) as any;
    proposal.operations[0].target.sourceUnitKeys = [
      "paragraph-1",
      "paragraph-1",
    ];
    proposal.operations[0].value = "First\nSecond";

    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
  });

  it("accepts allowlisted selection format changes and rejects unsafe tags or attributes", () => {
    const request = createRequest();
    request.allowedOperations = ["format_selection"];
    assert.equal(aiEditRequestSchema.safeParse(request).success, true);

    const proposal: any = {
      ...createProposal(request),
      summary: "Format the selected text",
      operations: [{
        operationId: "operation-format",
        type: "format_selection",
        target: request.context.selection.kind === "text"
          ? request.context.selection.range
          : undefined,
        addTags: ["b", "i"],
        removeTags: [],
      }],
    };
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, true);
    proposal.operations[0]!.addTags = [];
    proposal.operations[0]!.removeTags = ["i"];
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, true);
    proposal.operations[0]!.removeTags = ["script"];
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);

    const attributed = structuredClone(proposal) as any;
    attributed.operations[0].removeTags = ["i"];
    attributed.operations[0].attrs = { onclick: "attack()" };
    assert.equal(aiEditProposalSchema.safeParse(attributed).success, false);
  });

  it("requires real, unambiguous format changes and allows a pure batch", () => {
    const request = createRequest();
    request.allowedOperations = ["format_selection"];
    const proposal: any = {
      ...createProposal(request),
      operations: [{
        operationId: "operation-format",
        type: "format_selection",
        target: {
          sourceKey: "text-1",
          from: 2,
          to: 2,
          expectedText: "",
        },
        addTags: ["b"],
        removeTags: [],
      }],
    };
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);

    proposal.operations[0]!.target = {
      sourceKey: "text-1",
      from: 0,
      to: 4,
      expectedText: "Beta",
    };
    proposal.operations[0]!.addTags = [];
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    proposal.operations[0]!.addTags = ["b", "b"];
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    proposal.operations[0]!.addTags = [];
    proposal.operations[0]!.removeTags = ["i", "i"];
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    proposal.operations[0]!.addTags = ["b"];
    proposal.operations[0]!.removeTags = ["b"];
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    proposal.operations[0]!.addTags = ["sup", "sub"];
    proposal.operations[0]!.removeTags = [];
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    proposal.operations[0]!.removeTags = [];
    proposal.operations[0]!.addTags = ["b"];
    proposal.operations.push({
      operationId: "operation-format-2",
      type: "format_selection",
      target: {
        sourceKey: "text-1",
        from: 5,
        to: 9,
        expectedText: "next",
      },
      addTags: ["i"],
      removeTags: [],
    });
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, true);
    proposal.operations[1]!.target = {
      sourceKey: "text-1",
      from: 3,
      to: 7,
      expectedText: "over",
    };
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    proposal.operations[1]!.target = {
      sourceKey: "text-1",
      from: 5,
      to: 9,
      expectedText: "next",
    };
    proposal.operations.push({
      operationId: "operation-replace",
      type: "replace_text",
      target: {
        sourceKey: "text-2",
        from: 0,
        to: 3,
        expectedText: "old",
      },
      value: "new",
    });
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
  });

  it("keeps deprecated single-tag wraps valid only as an atomic wire alias", () => {
    const request = createRequest();
    request.allowedOperations = ["wrap_selection"];
    assert.equal(aiEditRequestSchema.safeParse(request).success, true);

    const proposal: any = {
      ...createProposal(request),
      operations: [{
        operationId: "operation-wrap",
        type: "wrap_selection",
        target: request.context.selection.kind === "text"
          ? request.context.selection.range
          : undefined,
        tagName: "b",
      }],
    };
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, true);

    proposal.operations[0].tagName = "script";
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    proposal.operations[0].tagName = "b";
    proposal.operations[0].attrs = { onclick: "attack()" };
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
    delete proposal.operations[0].attrs;
    proposal.operations.push({
      ...proposal.operations[0],
      operationId: "operation-wrap-2",
    });
    assert.equal(aiEditProposalSchema.safeParse(proposal).success, false);
  });

  it("transports a deprecated wrap proposal only when the legacy request allows it", () => {
    const request = aiEditRequestSchema.parse(findContractFile(
      "fixtures",
      "wrap-selection-request.json",
    ));
    const proposal = aiEditProposalSchema.parse(findContractFile(
      "fixtures",
      "wrap-selection-proposal.json",
    ));
    const response = createAiTransportResponse(request, {
      kind: "proposal",
      proposal,
    });
    assert.equal(response.kind, "proposal");

    request.allowedOperations = ["format_selection"];
    assert.throws(
      () => createAiTransportResponse(request, { kind: "proposal", proposal }),
      /not allowed/,
    );
  });

  it("accepts an atomic proposal that combines text and math edits", () => {
    const textProposal = findContractFile(
      "fixtures",
      "replace-text-proposal.json",
    ) as any;
    const mathProposal = findContractFile(
      "fixtures",
      "set-math-latex-proposal.json",
    ) as any;
    textProposal.operations.push({
      ...mathProposal.operations[0],
      operationId: "operation-math",
    });

    assert.equal(aiEditProposalSchema.safeParse(textProposal).success, true);
  });

  it("accepts the frontend request shape", () => {
    assert.deepEqual(aiEditRequestSchema.parse(createRequest()), createRequest());
  });

  it("accepts an additive AI scope preprocessing request", () => {
    const request = createRequest();
    request.requestMode = "scope-resolution";
    assert.deepEqual(aiEditRequestSchema.parse(request), request);
  });

  it("accepts exact document candidates and rejects candidate text drift", () => {
    const request = createDocumentCandidateRequest();
    assert.deepEqual(aiEditRequestSchema.parse(request), request);

    request.context.editCandidates![0]!.text = "Different";
    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("accepts ordered semantic document blocks and rejects invalid references", () => {
    const request = createDocumentStructureRequest();
    assert.deepEqual(aiEditRequestSchema.parse(request), request);

    request.context.documentStructure!.blocks[1]!.sectionPath = ["missing"];
    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("includes semantic structure text in the declared context budget", () => {
    const request = createDocumentStructureRequest();
    request.context.budget!.usedContentCharacters = 40;

    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("requires literal-complete candidates to be explicitly untruncated", () => {
    const request = createDocumentCandidateRequest();
    request.context.editCandidatesTruncated = false;
    request.context.editCandidatesCompleteForLiteral = {
      matchText: "Alpha",
      replacementText: "Beta",
    };
    assert.equal(aiEditRequestSchema.safeParse(request).success, true);

    request.context.editCandidatesTruncated = true;
    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("validates exhaustive literal-format candidate intent", () => {
    const request = createDocumentCandidateRequest();
    request.context.editCandidatesTruncated = false;
    request.context.editCandidatesCompleteForLiteralFormatting = {
      matchText: "Alpha",
      targetScope: "matches",
      addTags: ["b"],
      removeTags: [],
    };
    assert.equal(aiEditRequestSchema.safeParse(request).success, true);

    request.context.editCandidatesTruncated = true;
    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
    request.context.editCandidatesTruncated = false;
    request.context.editCandidatesCompleteForLiteral = {
      matchText: "Alpha",
      replacementText: "Beta",
    };
    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("accepts ordered math candidates for a document-wide request", () => {
    const request = createDocumentMathCandidateRequest();
    assert.deepEqual(aiEditRequestSchema.parse(request), request);
  });

  it("keeps the additive P1 fields backward compatible with older v1 clients", () => {
    const request = createRequest();
    delete request.contextScope;
    delete request.conversation;
    delete request.context.budget;

    assert.equal(aiEditRequestSchema.safeParse(request).success, true);
  });

  it("uses UTF-16 code-unit lengths for expected text", () => {
    const request = createRequest();
    request.context.selection = {
      kind: "text",
      range: {
        sourceKey: "text-1",
        from: 0,
        to: 2,
        expectedText: "😀",
      },
    };
    assert.equal(aiEditRequestSchema.safeParse(request).success, true);
  });

  it("rejects an expectedText length that does not match its range", () => {
    const request = createRequest();
    if (request.context.selection.kind !== "text") {
      throw new Error("fixture must contain a text selection");
    }
    request.context.selection.range.to = 5;
    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("rejects conversation history over the v1 content budget", () => {
    const request = createRequest();
    request.conversation = {
      exchanges: [
        {
          instruction: "A".repeat(6_001),
          response: "B".repeat(6_000),
          outcome: "message",
        },
      ],
      truncated: false,
    };

    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("counts conversation edit references in the content budget", () => {
    const request = createRequest();
    request.conversation = {
      exchanges: [{
        instruction: "A",
        response: "B",
        outcome: "accepted",
        edit: {
          before: "C".repeat(6_000),
          after: "D".repeat(6_000),
        },
      }],
      truncated: false,
    };

    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("rejects inconsistent source-context budget metadata", () => {
    const request = createRequest();
    request.context.budget = {
      maxContentCharacters: 10,
      usedContentCharacters: 11,
      truncated: true,
      omittedNearbyNodeCount: 0,
      truncatedSourceKeys: [],
    };

    assert.equal(aiEditRequestSchema.safeParse(request).success, false);
  });

  it("rejects a proposal based on another source revision", () => {
    const request = createRequest();
    const proposal = createProposal(request, {
      baseVersion: { generation: 2, revision: 8 },
    });
    assert.throws(
      () =>
        createAiTransportResponse(request, { kind: "proposal", proposal }),
      /baseVersion/,
    );
  });

  it("rejects a provider operation not allowed by the request", () => {
    const request = createRequest();
    const proposal = aiEditProposalSchema.parse(findContractFile(
      "fixtures",
      "replace-selection-proposal.json",
    ));
    proposal.requestId = request.requestId;
    proposal.baseVersion = request.baseVersion;

    assert.throws(
      () => createAiTransportResponse(request, { kind: "proposal", proposal }),
      /not allowed/,
    );
  });
});
