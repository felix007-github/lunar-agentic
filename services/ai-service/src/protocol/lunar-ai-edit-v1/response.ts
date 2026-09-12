import { z } from "zod";
import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
  AI_TEXT_OFFSET_UNIT,
} from "./constants.js";
import {
  aiInlineFormatTagListSchema,
  aiLiteralFormattingTargetScopeSchema,
  boundedId,
  sourceText,
  type AiDocumentVersion,
} from "./primitives.js";
import {
  aiEditProposalSchema,
} from "./proposal.js";
import type { AiEditRequest } from "./request.js";

export const aiProviderResultSchema = z.discriminatedUnion("kind", [
  z
    .object({
      kind: z.literal("summary-chunk"),
      chunkIndex: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
      totalChunks: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
      overview: z.string().trim().min(1).max(4_000),
      keyPoints: z.array(z.string().trim().min(1).max(1_000)).min(1).max(12),
    })
    .strict(),
  z
    .object({
      kind: z.literal("scope-resolution"),
      scope: z.enum(["selection", "document"]),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("message"),
      message: z.string().trim().min(1).max(100_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("literal-resolution"),
      matchText: z.string().min(1).max(1_000_000),
      replacementText: sourceText,
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("literal-format-resolution"),
      matchText: z.string().min(1).max(1_000_000),
      targetScope: aiLiteralFormattingTargetScopeSchema,
      addTags: aiInlineFormatTagListSchema,
      removeTags: aiInlineFormatTagListSchema,
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict()
    .refine(
      (value) => value.addTags.length + value.removeTags.length > 0,
      { message: "literal formatting must add or remove at least one tag" },
    )
    .refine(
      (value) => !value.addTags.some((tag) => value.removeTags.includes(tag)),
      { message: "addTags and removeTags must be mutually exclusive" },
    )
    .refine(
      (value) => !(value.addTags.includes("sup") && value.addTags.includes("sub")),
      { message: "sup and sub cannot be added at the same time" },
    ),
  z
    .object({
      kind: z.literal("proposal"),
      proposal: aiEditProposalSchema,
    })
    .strict(),
]);

export const aiEditTransportResponseSchema = z.discriminatedUnion("kind", [
  z
    .object({
      kind: z.literal("summary-chunk"),
      protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
      offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
      requestId: boundedId,
      chunkIndex: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
      totalChunks: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
      overview: z.string().trim().min(1).max(4_000),
      keyPoints: z.array(z.string().trim().min(1).max(1_000)).min(1).max(12),
    })
    .strict(),
  z
    .object({
      kind: z.literal("scope-resolution"),
      protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
      offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
      requestId: boundedId,
      scope: z.enum(["selection", "document"]),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("message"),
      protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
      offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
      requestId: boundedId,
      message: z.string().trim().min(1).max(100_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("literal-resolution"),
      protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
      offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
      requestId: boundedId,
      matchText: z.string().min(1).max(1_000_000),
      replacementText: sourceText,
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("literal-format-resolution"),
      protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
      offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
      requestId: boundedId,
      matchText: z.string().min(1).max(1_000_000),
      targetScope: aiLiteralFormattingTargetScopeSchema,
      addTags: aiInlineFormatTagListSchema,
      removeTags: aiInlineFormatTagListSchema,
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict()
    .refine(
      (value) => value.addTags.length + value.removeTags.length > 0,
      { message: "literal formatting must add or remove at least one tag" },
    )
    .refine(
      (value) => !value.addTags.some((tag) => value.removeTags.includes(tag)),
      { message: "addTags and removeTags must be mutually exclusive" },
    )
    .refine(
      (value) => !(value.addTags.includes("sup") && value.addTags.includes("sub")),
      { message: "sup and sub cannot be added at the same time" },
    ),
  z
    .object({
      kind: z.literal("proposal"),
      protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
      offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
      requestId: boundedId,
      proposal: aiEditProposalSchema,
    })
    .strict(),
]);

export type AiProviderResult = z.infer<typeof aiProviderResultSchema>;
export type AiEditTransportResponse = z.infer<
  typeof aiEditTransportResponseSchema
>;

function versionsEqual(left: AiDocumentVersion, right: AiDocumentVersion) {
  return (
    left.generation === right.generation && left.revision === right.revision
  );
}

export function createAiTransportResponse(
  request: AiEditRequest,
  providerValue: unknown,
): AiEditTransportResponse {
  const result = aiProviderResultSchema.parse(providerValue);
  if (result.kind === "message") {
    return {
      kind: "message",
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: request.requestId,
      message: result.message,
    };
  }
  if (result.kind === "summary-chunk") {
    return {
      ...result,
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: request.requestId,
    };
  }
  if (result.kind === "scope-resolution") {
    return {
      ...result,
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: request.requestId,
    };
  }
  if (
    result.kind === "literal-resolution" ||
    result.kind === "literal-format-resolution"
  ) {
    return {
      ...result,
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: request.requestId,
    };
  }

  if (result.proposal.requestId !== request.requestId) {
    throw new AiProviderContractError(
      "request-mismatch",
      "Provider proposal requestId does not match the active request.",
    );
  }
  if (!versionsEqual(result.proposal.baseVersion, request.baseVersion)) {
    throw new AiProviderContractError(
      "version-mismatch",
      "Provider proposal baseVersion does not match the request snapshot.",
    );
  }
  const disallowedOperation = result.proposal.operations.find(
    (operation) => !request.allowedOperations.includes(operation.type),
  );
  if (disallowedOperation) {
    throw new AiProviderContractError(
      "operation-not-allowed",
      `Provider operation ${disallowedOperation.type} was not allowed by the request.`,
    );
  }
  return {
    kind: "proposal",
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId: request.requestId,
    proposal: result.proposal,
  };
}

export class AiProviderContractError extends Error {
  constructor(
    readonly code:
      | "request-mismatch"
      | "version-mismatch"
      | "operation-not-allowed",
    message: string,
  ) {
    super(message);
    this.name = "AiProviderContractError";
  }
}
