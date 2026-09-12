import { randomUUID } from "node:crypto";
import type { ModelOutput } from "../../llm/model-output.js";
import type {
  AiEditRequest,
  AiProviderResult,
} from "../../protocol/lunar-ai-edit-v1.js";

export function modelOutputIsNoOp(
  request: AiEditRequest,
  result: ModelOutput,
) {
  const selection = request.context.selection;
  switch (result.kind) {
    case "replace_selection": {
      const selectedText = selection.kind === "text"
        ? selection.range.expectedText
        : selection.kind === "multi_text" ||
            selection.kind === "multi_block_text"
          ? selection.target.expectedText
          : undefined;
      return selectedText !== undefined && result.replacementText === selectedText;
    }
    case "replace_candidate": {
      const candidate = request.context.editCandidates?.find(
        (value) => value.candidateId === result.candidateId,
      );
      return candidate !== undefined && result.replacementText === candidate.text;
    }
    case "replace_all_text":
      return result.matchText === result.replacementText;
    case "format_all_text":
      return false;
    case "set_math_latex":
      return selection.kind === "math" &&
        result.latex === selection.target.expectedLatex;
    case "insert_math":
    case "document_summary":
    case "format_selection":
      return false;
    case "set_math_candidate": {
      const candidate = request.context.mathEditCandidates?.find(
        (value) => value.candidateId === result.candidateId,
      );
      return candidate !== undefined && result.latex === candidate.latex;
    }
    case "edit_batch":
      return result.edits.some((edit) => {
        if (edit.kind === "replace_candidate") {
          const candidate = request.context.editCandidates?.find(
            (value) => value.candidateId === edit.candidateId,
          );
          return candidate !== undefined &&
            edit.replacementText === candidate.text;
        }
        if (edit.kind === "format_candidate") {
          return false;
        }
        const candidate = request.context.mathEditCandidates?.find(
          (value) => value.candidateId === edit.candidateId,
        );
        return candidate !== undefined && edit.latex === candidate.latex;
      });
    case "message":
      return false;
  }
}

export function summaryContainsHan(
  result: Extract<ModelOutput, { kind: "document_summary" }>,
) {
  return /[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]/u.test([
    result.overview,
    ...result.keyPoints,
  ].join("\n"));
}

export function createDocumentSummaryProposal(
  request: AiEditRequest,
  result: Extract<ModelOutput, { kind: "document_summary" }>,
): AiProviderResult {
  return {
    kind: "proposal",
    proposal: {
      protocolVersion: request.protocolVersion,
      offsetUnit: request.offsetUnit,
      requestId: request.requestId,
      proposalId: `proposal-${randomUUID()}`,
      baseVersion: request.baseVersion,
      summary: result.summary,
      operations: [{
        operationId: `operation-${randomUUID()}`,
        type: "upsert_summary",
        templateId: "document-summary-v1",
        value: {
          title: "Content Summary",
          overview: result.overview,
          keyPoints: [...result.keyPoints],
        },
      }],
    },
  };
}
