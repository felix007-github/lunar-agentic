import { z } from "zod";
import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_MAX_CONVERSATION_CONTENT_CHARACTERS,
  AI_MAX_CONVERSATION_EXCHANGES,
  AI_TEXT_OFFSET_UNIT,
} from "./constants.js";
import {
  aiEditorContextSchema,
  aiSummaryChunkDescriptorSchema,
} from "./context.js";
import {
  aiDocumentVersionSchema,
  boundedId,
  sourceText,
} from "./primitives.js";

export const aiContextScopeSchema = z.enum([
  "focused-block",
  "surrounding",
  "document-outline",
  "full-document",
]);

export const aiConversationEditReferenceSchema = z
  .object({
    before: sourceText,
    after: sourceText,
  })
  .strict();

export const aiConversationExchangeSchema = z
  .object({
    instruction: z.string().min(1).max(100_000),
    response: z.string().min(1).max(100_000),
    outcome: z.enum(["message", "accepted", "rejected"]),
    edit: aiConversationEditReferenceSchema.optional(),
  })
  .strict();

export const aiConversationContextSchema = z
  .object({
    exchanges: z
      .array(aiConversationExchangeSchema)
      .max(AI_MAX_CONVERSATION_EXCHANGES),
    truncated: z.boolean(),
  })
  .strict()
  .superRefine((conversation, context) => {
    const contentCharacters = conversation.exchanges.reduce(
      (total, exchange) =>
        total +
        exchange.instruction.length +
        exchange.response.length +
        (exchange.edit?.before.length || 0) +
        (exchange.edit?.after.length || 0),
      0,
    );
    if (contentCharacters > AI_MAX_CONVERSATION_CONTENT_CHARACTERS) {
      context.addIssue({
        code: "custom",
        path: ["exchanges"],
        message:
          "conversation content exceeds the supported character budget",
      });
    }
  });

export const aiEditRequestSchema = z
  .object({
    protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
    offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
    requestId: boundedId,
    conversationId: boundedId,
    documentId: boundedId,
    baseVersion: aiDocumentVersionSchema,
    instruction: z.string().trim().min(1).max(100_000),
    requestMode: z.enum([
      "edit",
      "scope-resolution",
      "summary-chunk",
      "summary-reduce",
    ]).optional(),
    summaryChunk: aiSummaryChunkDescriptorSchema.optional(),
    allowedOperations: z
      .array(z.enum([
        "replace_text",
        "wrap_selection",
        "format_selection",
        "replace_selection",
        "replace_block_range",
        "set_math_latex",
        "insert_math",
        "upsert_summary",
      ]))
      .min(1)
      .max(8)
      .refine((operations) => new Set(operations).size === operations.length, {
        message: "allowedOperations must not contain duplicates",
      }),
    context: aiEditorContextSchema,
    contextScope: aiContextScopeSchema.optional(),
    conversation: aiConversationContextSchema.optional(),
  })
  .strict()
  .superRefine((request, context) => {
    const mode = request.requestMode ?? "edit";
    if (mode === "summary-chunk") {
      if (!request.summaryChunk) {
        context.addIssue({
          code: "custom",
          path: ["summaryChunk"],
          message: "summary-chunk requests require chunk metadata",
        });
      }
      if (
        request.context.selection.kind !== "none" ||
        !request.context.documentStructure?.blocks.length ||
        request.context.documentStructure.truncated ||
        request.context.documentSummaryParts !== undefined ||
        !request.allowedOperations.includes("upsert_summary")
      ) {
        context.addIssue({
          code: "custom",
          path: ["context", "documentStructure"],
          message: "summary-chunk requests require one complete semantic chunk",
        });
      }
      return;
    }
    if (mode === "summary-reduce") {
      if (
        request.summaryChunk !== undefined ||
        request.context.selection.kind !== "none" ||
        !request.context.documentSummaryParts?.length ||
        request.context.documentStructure !== undefined ||
        !request.allowedOperations.includes("upsert_summary")
      ) {
        context.addIssue({
          code: "custom",
          path: ["context", "documentSummaryParts"],
          message: "summary-reduce requests require complete ordered summary parts",
        });
      }
      return;
    }
    if (
      request.summaryChunk !== undefined ||
      request.context.documentSummaryParts !== undefined
    ) {
      context.addIssue({
        code: "custom",
        path: ["requestMode"],
        message: "summary staging fields require a summary request mode",
      });
    }
  });

export type AiEditRequest = z.infer<typeof aiEditRequestSchema>;
