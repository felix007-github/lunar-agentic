import { z } from "zod";

export const CONSOLIDATION_CHAT_PROTOCOL = "consolidation-chat/v1" as const;

const chatMessageSchema = z.object({
  role: z.enum(["user", "assistant"]),
  content: z.string().trim().min(1).max(4_000),
}).strict();

const selectedAmendmentSchema = z.object({
  id: z.string().trim().min(1).max(512),
  type: z.enum(["insert", "delete", "replace", "amend"]),
  instruction: z.string().max(20_000),
  sourceText: z.string().max(20_000),
  targetChanges: z.array(z.object({
    anchorId: z.string().max(512),
    text: z.string().max(10_000),
    action: z.string().max(128),
  }).strict()).max(100),
}).strict();

const validationSummarySchema = z.object({
  status: z.enum(["verified", "needs-review", "mismatch", "missing"]),
  checks: z.array(z.object({
    title: z.string().max(512),
    status: z.enum(["verified", "needs-review", "mismatch", "missing"]),
    summary: z.string().max(4_000),
  }).strict()).max(20),
}).strict();

export const consolidationChatRequestSchema = z.object({
  protocolVersion: z.literal(CONSOLIDATION_CHAT_PROTOCOL),
  requestId: z.string().trim().min(1).max(256),
  documentId: z.string().trim().min(1).max(512),
  message: z.string().trim().min(1).max(4_000),
  history: z.array(chatMessageSchema).max(12).default([]),
  reviewSummary: z.object({
    totalAmendments: z.number().int().min(0).max(100_000),
    validatedAmendments: z.number().int().min(0).max(100_000),
    amendmentsNeedingReview: z.number().int().min(0).max(100_000),
  }).strict(),
  selectedAmendment: selectedAmendmentSchema.optional(),
  validation: validationSummarySchema.optional(),
}).strict();

export type ConsolidationChatRequest = z.infer<
  typeof consolidationChatRequestSchema
>;

export type ConsolidationChatProviderResult = Readonly<{
  message: string;
}>;

export function createConsolidationChatResponse(
  request: ConsolidationChatRequest,
  result: ConsolidationChatProviderResult,
) {
  return {
    protocolVersion: CONSOLIDATION_CHAT_PROTOCOL,
    requestId: request.requestId,
    message: z.string().trim().min(1).max(100_000).parse(result.message),
  };
}
