import { randomUUID } from "node:crypto";
import type { ChatModelClient } from "../llm/chat-model-client.js";
import {
  parseModelOutput,
  parseModelOutputOrPlainMessage,
} from "../llm/model-output.js";
import {
  createEnglishSummaryRepairMessages,
  createModelMessages,
  createNoOpRepairMessages,
  createScopeResolutionMessages,
} from "../llm/prompt.js";
import { parseScopeResolutionOutput } from "../llm/scope-output.js";
import {
  createConsolidationValidationMessages,
  parseConsolidationValidationOutput,
} from "../llm/consolidation-validation-prompt.js";
import { createConsolidationChatMessages } from "../llm/consolidation-chat-prompt.js";
import type { ConsolidationChatRequest } from "../protocol/consolidation-chat-v1.js";
import type {
  ConsolidationValidationProviderResult,
  ConsolidationValidationRequest,
} from "../protocol/consolidation-validation-v1.js";
import {
  AI_MAX_EDIT_OPERATIONS,
  type AiEditRequest,
  type AiProviderResult,
} from "../protocol/lunar-ai-edit-v1.js";
import {
  AiProviderOutputError,
  type AiProvider,
  type AiProviderOptions,
} from "./provider.js";

import {
  collectLiteralCandidateMatches,
  hasOverlappingMatches,
  resolveBatchOperations,
} from "./gateway/candidate-operations.js";
import {
  normalizeSelectionFormattingOutput,
  tagsEqual,
} from "./gateway/formatting-policy.js";
import {
  createDocumentSummaryProposal,
  modelOutputIsNoOp,
  summaryContainsHan,
} from "./gateway/model-output-policy.js";
import { handleStagedSummaryRequest } from "./gateway/staged-summary.js";

/*
 * The model only expresses edit intent. Trusted source coordinates are resolved
 * by the policy modules before a proposal is returned to the editor.
 */
export class GatewayAiProvider implements AiProvider {
  readonly id = "openai-compatible-gateway";

  constructor(private readonly client: ChatModelClient) {}

  async chatConsolidation(
    request: ConsolidationChatRequest,
    options: AiProviderOptions,
  ) {
    if (options.signal.aborted) {
      throw new DOMException("The request was aborted.", "AbortError");
    }
    const response = await this.client.complete({
      messages: createConsolidationChatMessages(request),
      signal: options.signal,
    });
    const message = response.content.trim();
    if (!message) {
      throw new AiProviderOutputError("The AI model returned an empty chat response.");
    }
    return { message };
  }

  async validateConsolidation(
    request: ConsolidationValidationRequest,
    options: AiProviderOptions,
  ): Promise<ConsolidationValidationProviderResult> {
    if (options.signal.aborted) {
      throw new DOMException("The request was aborted.", "AbortError");
    }
    const response = await this.client.complete({
      messages: createConsolidationValidationMessages(request),
      signal: options.signal,
    });
    return parseConsolidationValidationOutput(response.content);
  }

  async respond(
    request: AiEditRequest,
    options: AiProviderOptions,
  ): Promise<AiProviderResult> {
    if (options.signal.aborted) {
      throw new DOMException("The request was aborted.", "AbortError");
    }

    if (request.requestMode === "scope-resolution") {
      const response = await this.client.complete({
        messages: createScopeResolutionMessages(request),
        signal: options.signal,
      });
      const resolution = parseScopeResolutionOutput(response.content);
      return {
        kind: "scope-resolution",
        scope: resolution.scope,
        summary: resolution.summary,
      };
    }

    if (
      request.requestMode === "summary-chunk" ||
      request.requestMode === "summary-reduce"
    ) {
      return handleStagedSummaryRequest(this.client, request, options.signal);
    }

    const selection = request.context.selection;
    const selectedText = selection.kind === "text"
      ? selection.range.expectedText
      : selection.kind === "multi_text" || selection.kind === "multi_block_text"
        ? selection.target.expectedText
        : "";
    const candidates = request.context.editCandidates ?? [];
    const mathCandidates = request.context.mathEditCandidates ?? [];
    const documentStructure = request.context.documentStructure;
    if (
      !selectedText &&
      selection.kind !== "none" &&
      selection.kind !== "math" &&
      !(selection.kind === "node" && candidates.length) &&
      !mathCandidates.length
    ) {
      return {
        kind: "message",
        message: "当前选区不是可编辑文字，请重新选择文字或取消选区后使用智能全文定位。",
      };
    }
    if (
      selection.kind === "none" &&
      !candidates.length &&
      !mathCandidates.length &&
      !documentStructure?.blocks.length &&
      request.requestMode !== "edit"
    ) {
      return {
        kind: "message",
        message: "当前上下文没有可编辑的全文候选，请选择“智能全文”或先选中文字。",
      };
    }

    const response = await this.client.complete({
      messages: createModelMessages(request),
      signal: options.signal,
    });
    let result = normalizeSelectionFormattingOutput(
      request,
      parseModelOutputOrPlainMessage(response.content),
    );
    if (modelOutputIsNoOp(request, result)) {
      const repairedResponse = await this.client.complete({
        messages: createNoOpRepairMessages(request, result),
        signal: options.signal,
      });
      result = normalizeSelectionFormattingOutput(
        request,
        parseModelOutput(repairedResponse.content),
      );
    }
    if (result.kind === "document_summary" && summaryContainsHan(result)) {
      const repairedResponse = await this.client.complete({
        messages: createEnglishSummaryRepairMessages(request, result),
        signal: options.signal,
      });
      result = normalizeSelectionFormattingOutput(
        request,
        parseModelOutput(repairedResponse.content),
      );
      if (result.kind !== "document_summary" || summaryContainsHan(result)) {
        return {
          kind: "message",
          message: "模型没有返回符合要求的英文摘要，本次未生成修改。",
        };
      }
    }
    if (result.kind === "message") {
      return result;
    }
    if (result.kind === "format_selection") {
      const supportsFormatSelection = request.allowedOperations.includes(
        "format_selection",
      );
      const supportsLegacyWrap = request.allowedOperations.includes(
        "wrap_selection",
      );
      if (
        selection.kind !== "text" ||
        selection.range.to === selection.range.from ||
        (!supportsFormatSelection && !supportsLegacyWrap)
      ) {
        return {
          kind: "message",
          message: "当前选区不支持所请求的行内格式，请只选择同一文本节点中的非空文字。",
        };
      }
      if (!supportsFormatSelection) {
        if (
          result.addTags.length !== 1 ||
          result.removeTags.length !== 0
        ) {
          return {
            kind: "message",
            message:
              "当前客户端仅支持旧版单一格式操作；组合添加或移除格式需要升级编辑器后重试。",
          };
        }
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
              type: "wrap_selection",
              target: { ...selection.range },
              tagName: result.addTags[0]!,
            }],
          },
        };
      }
      return {
        kind: "proposal",
        proposal: {
          protocolVersion: request.protocolVersion,
          offsetUnit: request.offsetUnit,
          requestId: request.requestId,
          proposalId: `proposal-${randomUUID()}`,
          baseVersion: request.baseVersion,
          summary: "Generate or update the document summary.",
          operations: [{
            operationId: `operation-${randomUUID()}`,
            type: "format_selection",
            target: { ...selection.range },
            addTags: [...result.addTags],
            removeTags: [...result.removeTags],
          }],
        },
      };
    }
    if (
      request.context.editCandidatesCompleteForLiteral !== undefined &&
      (
        result.kind !== "replace_all_text" ||
        result.matchText !==
          request.context.editCandidatesCompleteForLiteral.matchText ||
        result.replacementText !==
          request.context.editCandidatesCompleteForLiteral.replacementText
      )
    ) {
      return {
        kind: "message",
        message:
          "模型返回的修改与已完成全文定位的原文不一致，未生成部分修改。",
      };
    }
    const completeLiteralFormatting =
      request.context.editCandidatesCompleteForLiteralFormatting;
    if (
      completeLiteralFormatting !== undefined &&
      (
        result.kind !== "format_all_text" ||
        result.matchText !== completeLiteralFormatting.matchText ||
        result.targetScope !== completeLiteralFormatting.targetScope ||
        !tagsEqual(result.addTags, completeLiteralFormatting.addTags) ||
        !tagsEqual(result.removeTags, completeLiteralFormatting.removeTags)
      )
    ) {
      return {
        kind: "message",
        message:
          "模型返回的格式修改与已完成全文定位的目标不一致，未生成部分修改。",
      };
    }

    if (result.kind === "document_summary") {
      const hasCompleteSummaryContext = documentStructure
        ? documentStructure.blocks.length > 0 && !documentStructure.truncated
        : candidates.length > 0 &&
          request.context.editCandidatesTruncated === false;
      if (
        selection.kind !== "none" ||
        !request.allowedOperations.includes("upsert_summary") ||
        !hasCompleteSummaryContext
      ) {
        return {
          kind: "message",
          message: "生成全文摘要需要完整、未裁剪的文档上下文，本次未生成部分摘要。",
        };
      }
      return createDocumentSummaryProposal(request, result);
    }

    if (result.kind === "insert_math") {
      if (
        selection.kind !== "text" ||
        !request.allowedOperations.includes("insert_math")
      ) {
        return {
          kind: "message",
          message: "当前选区不支持相对插入公式，请只选择同一文本节点中的一段文字。",
        };
      }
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
            type: "insert_math",
            target: {
              anchor: { ...selection.range },
              placement: result.placement,
              display: "inline",
            },
            value: result.latex,
          }],
        },
      };
    }

    if (result.kind === "edit_batch") {
      const resolved = resolveBatchOperations(request, result);
      if (resolved.kind === "message") {
        return resolved;
      }
      return {
        kind: "proposal",
        proposal: {
          protocolVersion: request.protocolVersion,
          offsetUnit: request.offsetUnit,
          requestId: request.requestId,
          proposalId: `proposal-${randomUUID()}`,
          baseVersion: request.baseVersion,
          summary: result.summary,
          operations: resolved.operations,
        },
      };
    }

    if (result.kind === "set_math_candidate") {
      const candidate = mathCandidates.find(
        (value) => value.candidateId === result.candidateId,
      );
      if (!candidate) {
        return {
          kind: "message",
          message: "模型返回的公式候选不存在或已失效，未生成修改。",
        };
      }
      if (result.latex === candidate.latex) {
        return {
          kind: "message",
          message: "模型返回的公式与当前 LaTeX 相同，没有可预览的修改。",
        };
      }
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
            type: "set_math_latex",
            target: { ...candidate.target },
            value: result.latex,
          }],
        },
      };
    }

    if (selection.kind === "math") {
      if (result.kind !== "set_math_latex") {
        return {
          kind: "message",
          message: "当前存在明确公式选区，模型不得修改公式之外的内容，未生成修改。",
        };
      }
      if (result.latex === selection.target.expectedLatex) {
        return {
          kind: "message",
          message: "模型返回的公式与当前 LaTeX 相同，没有可预览的修改。",
        };
      }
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
            type: "set_math_latex",
            target: { ...selection.target },
            value: result.latex,
          }],
        },
      };
    }

    if (selection.kind === "none") {
      if (result.kind === "format_all_text") {
        if (request.contextScope !== "full-document") {
          return {
            kind: "message",
            message: "全文候选不完整，无法保证格式化所有匹配内容，未生成部分修改。",
          };
        }
        if (!request.allowedOperations.includes("format_selection")) {
          return {
            kind: "message",
            message: "当前客户端不支持全文批量格式修改，请升级编辑器后重试。",
          };
        }
        if (
          request.context.editCandidatesTruncated !== false ||
          (
            result.targetScope === "containing-blocks" &&
            completeLiteralFormatting === undefined
          )
        ) {
          return {
            kind: "literal-format-resolution",
            matchText: result.matchText,
            targetScope: result.targetScope,
            addTags: [...result.addTags],
            removeTags: [...result.removeTags],
            summary: result.summary,
          };
        }
        const matches = result.targetScope === "containing-blocks"
          ? candidates.map((candidate) => ({
              candidate,
              from: candidate.target.from,
              to: candidate.target.to,
            }))
          : collectLiteralCandidateMatches(candidates, result.matchText);
        if (!matches.length) {
          return {
            kind: "message",
            message: result.targetScope === "containing-blocks"
              ? `全文可编辑内容中没有找到包含“${result.matchText}”的段落。`
              : `全文可编辑内容中没有找到精确文本“${result.matchText}”。`,
          };
        }
        if (matches.length > AI_MAX_EDIT_OPERATIONS) {
          return {
            kind: "message",
            message: `全文匹配超过 ${AI_MAX_EDIT_OPERATIONS} 处，请缩小范围或拆分指令。`,
          };
        }
        if (hasOverlappingMatches(matches)) {
          return {
            kind: "message",
            message: "全文候选包含重叠的文本范围，无法安全生成批量格式修改。",
          };
        }
        return {
          kind: "proposal",
          proposal: {
            protocolVersion: request.protocolVersion,
            offsetUnit: request.offsetUnit,
            requestId: request.requestId,
            proposalId: `proposal-${randomUUID()}`,
            baseVersion: request.baseVersion,
            summary: result.summary,
            operations: matches.map((match) => ({
              operationId: `operation-${randomUUID()}`,
              type: "format_selection" as const,
              target: {
                sourceKey: match.candidate.target.sourceKey,
                from: match.from,
                to: match.to,
                expectedText: result.targetScope === "containing-blocks"
                  ? match.candidate.text
                  : result.matchText,
              },
              addTags: [...result.addTags],
              removeTags: [...result.removeTags],
            })),
          },
        };
      }
      if (result.kind === "replace_all_text") {
        if (request.contextScope !== "full-document") {
          return {
            kind: "message",
            message: "全文候选不完整，无法保证替换所有匹配内容，未生成部分修改。",
          };
        }
        if (result.matchText === result.replacementText) {
          return {
            kind: "message",
            message: "批量替换的新旧内容相同，没有可预览的修改。",
          };
        }
        if (request.context.editCandidatesTruncated !== false) {
          return {
            kind: "literal-resolution",
            matchText: result.matchText,
            replacementText: result.replacementText,
            summary: result.summary,
          };
        }
        const matches = collectLiteralCandidateMatches(
          candidates,
          result.matchText,
        );
        if (!matches.length) {
          return {
            kind: "message",
            message: `全文可编辑内容中没有找到精确文本“${result.matchText}”。`,
          };
        }
        if (matches.length > AI_MAX_EDIT_OPERATIONS) {
          return {
            kind: "message",
            message: `全文匹配超过 ${AI_MAX_EDIT_OPERATIONS} 处，请缩小范围或拆分指令。`,
          };
        }
        if (hasOverlappingMatches(matches)) {
          return {
            kind: "message",
            message: "全文候选包含重叠的文本范围，无法安全生成批量修改。",
          };
        }
        return {
          kind: "proposal",
          proposal: {
            protocolVersion: request.protocolVersion,
            offsetUnit: request.offsetUnit,
            requestId: request.requestId,
            proposalId: `proposal-${randomUUID()}`,
            baseVersion: request.baseVersion,
            summary: result.summary,
            operations: matches.map((match) => ({
              operationId: `operation-${randomUUID()}`,
              type: "replace_text" as const,
              target: {
                sourceKey: match.candidate.target.sourceKey,
                from: match.from,
                to: match.to,
                expectedText: result.matchText,
              },
              value: result.replacementText,
            })),
          },
        };
      }
      if (result.kind !== "replace_candidate") {
        return {
          kind: "message",
          message: "模型没有从全文候选中返回一个明确目标，未生成修改。",
        };
      }
      const candidate = candidates.find(
        (value) => value.candidateId === result.candidateId,
      );
      if (!candidate) {
        return {
          kind: "message",
          message: "模型返回的全文候选已失效或不存在，未生成修改。",
        };
      }
      if (result.replacementText === candidate.text) {
        return {
          kind: "message",
          message: "模型返回的内容与目标内容相同，没有可预览的修改。",
        };
      }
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
            type: "replace_text",
            target: { ...candidate.target },
            value: result.replacementText,
          }],
        },
      };
    }

    if (selection.kind === "node") {
      if (request.context.editCandidatesTruncated !== false) {
        return {
          kind: "message",
          message: "所选节点的可编辑子节点不完整，未生成部分修改。",
        };
      }
      if (result.kind !== "replace_candidate") {
        return {
          kind: "message",
          message: "模型没有针对所选节点中的明确子节点生成修改。",
        };
      }
      const candidate = candidates.find(
        (value) => value.candidateId === result.candidateId,
      );
      if (!candidate) {
        return {
          kind: "message",
          message: "模型返回的节点子项不存在或已失效，未生成修改。",
        };
      }
      if (result.replacementText === candidate.text) {
        return {
          kind: "message",
          message: "模型返回的内容与节点子项相同，没有可预览的修改。",
        };
      }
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
            type: "replace_text",
            target: { ...candidate.target },
            value: result.replacementText,
          }],
        },
      };
    }

    if (
      selection.kind !== "text" &&
      selection.kind !== "multi_text" &&
      selection.kind !== "multi_block_text"
    ) {
      return {
        kind: "message",
        message: "当前选区不是可编辑文字，未生成修改。",
      };
    }

    if (result.kind !== "replace_selection") {
      return {
        kind: "message",
        message: "当前存在明确选区，模型不得改到选区之外，未生成修改。",
      };
    }
    if (
      selection.kind === "multi_block_text" &&
      /[\r\n]/.test(result.replacementText)
    ) {
      return {
        kind: "message",
        message: "当前跨段落编辑只支持合并成一个段落，模型返回内容包含换行，未生成修改。",
      };
    }
    if (result.replacementText === selectedText) {
      return {
        kind: "message",
        message: "模型返回的内容与选中内容相同，没有可预览的修改。",
      };
    }

    return {
      kind: "proposal",
      proposal: {
        protocolVersion: request.protocolVersion,
        offsetUnit: request.offsetUnit,
        requestId: request.requestId,
        proposalId: `proposal-${randomUUID()}`,
        baseVersion: request.baseVersion,
        summary: result.summary,
        operations: [
          selection.kind === "text"
            ? {
                operationId: `operation-${randomUUID()}`,
                type: "replace_text",
                target: { ...selection.range },
                value: result.replacementText,
              }
            : selection.kind === "multi_text"
              ? {
                operationId: `operation-${randomUUID()}`,
                type: "replace_selection",
                target: {
                  ...selection.target,
                  ranges: selection.target.ranges.map((range) => ({ ...range })),
                },
                value: result.replacementText,
              }
              : {
                operationId: `operation-${randomUUID()}`,
                type: "replace_block_range",
                target: {
                  ...selection.target,
                  sourceUnitKeys: [...selection.target.sourceUnitKeys],
                  start: { ...selection.target.start },
                  end: { ...selection.target.end },
                },
                value: result.replacementText,
              },
        ],
      },
    };
  }
}
