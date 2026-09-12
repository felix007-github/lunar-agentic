import { z } from "zod";
import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_MAX_EDIT_OPERATIONS,
  AI_TEXT_OFFSET_UNIT,
} from "./constants.js";
import {
  aiDocumentVersionSchema,
  aiInlineFormatTagListSchema,
  aiInlineWrapTagNameSchema,
  aiMathNodeAnchorSchema,
  aiMultiBlockTextRangeAnchorSchema,
  aiMultiTextRangeAnchorSchema,
  aiTextRangeAnchorSchema,
  boundedId,
  sourceText,
} from "./primitives.js";

export const aiReplaceTextOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("replace_text"),
    target: aiTextRangeAnchorSchema,
    value: sourceText,
  })
  .strict();

export const aiReplaceSelectionOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("replace_selection"),
    target: aiMultiTextRangeAnchorSchema,
    value: sourceText,
  })
  .strict();

export const aiReplaceBlockRangeOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("replace_block_range"),
    target: aiMultiBlockTextRangeAnchorSchema,
    value: sourceText.refine((value) => !/[\r\n]/.test(value), {
      message: "a block-range replacement must be one paragraph without CR/LF",
    }),
  })
  .strict();

export const aiSetMathLatexOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("set_math_latex"),
    target: aiMathNodeAnchorSchema,
    value: sourceText,
  })
  .strict()
  .superRefine((operation, context) => {
    if (operation.value === operation.target.expectedLatex) {
      context.addIssue({
        code: "custom",
        path: ["value"],
        message: "replacement LaTeX must differ from expectedLatex",
      });
    }
  });

export const aiInsertMathOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("insert_math"),
    target: z
      .object({
        anchor: aiTextRangeAnchorSchema,
        placement: z.enum(["before", "after"]),
        display: z.literal("inline"),
      })
      .strict(),
    value: sourceText.refine((value) => value.length > 0, {
      message: "inserted formula LaTeX must not be empty",
    }),
  })
  .strict();

export const aiUpsertSummaryOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("upsert_summary"),
    templateId: z.literal("document-summary-v1"),
    value: z.object({
      title: z.string().trim().min(1).max(200),
      overview: z.string().trim().min(1).max(4_000),
      keyPoints: z.array(z.string().trim().min(1).max(1_000)).min(1).max(12),
    }).strict(),
  })
  .strict();

export const aiFormatSelectionOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("format_selection"),
    target: aiTextRangeAnchorSchema.refine(
      (range) => range.to > range.from,
      { message: "formatted selection target must not be empty" },
    ),
    addTags: aiInlineFormatTagListSchema,
    removeTags: aiInlineFormatTagListSchema,
  })
  .strict()
  .superRefine((operation, context) => {
    if (operation.addTags.length + operation.removeTags.length === 0) {
      context.addIssue({
        code: "custom",
        path: ["addTags"],
        message: "format_selection must add or remove at least one tag",
      });
    }
    const removeTags = new Set(operation.removeTags);
    if (operation.addTags.some((tag) => removeTags.has(tag))) {
      context.addIssue({
        code: "custom",
        path: ["removeTags"],
        message: "addTags and removeTags must be mutually exclusive",
      });
    }
    if (operation.addTags.includes("sup") && operation.addTags.includes("sub")) {
      context.addIssue({
        code: "custom",
        path: ["addTags"],
        message: "sup and sub cannot be added at the same time",
      });
    }
  });

export const aiWrapSelectionOperationSchema = z
  .object({
    operationId: boundedId,
    type: z.literal("wrap_selection"),
    target: aiTextRangeAnchorSchema.refine(
      (range) => range.to > range.from,
      { message: "wrapped selection target must not be empty" },
    ),
    tagName: aiInlineWrapTagNameSchema,
  })
  .strict();

export const aiEditOperationSchema = z.discriminatedUnion("type", [
  aiReplaceTextOperationSchema,
  aiReplaceSelectionOperationSchema,
  aiWrapSelectionOperationSchema,
  aiFormatSelectionOperationSchema,
  aiReplaceBlockRangeOperationSchema,
  aiSetMathLatexOperationSchema,
  aiInsertMathOperationSchema,
  aiUpsertSummaryOperationSchema,
]);

export const aiEditProposalSchema = z
  .object({
    protocolVersion: z.literal(AI_EDIT_PROTOCOL_VERSION),
    offsetUnit: z.literal(AI_TEXT_OFFSET_UNIT),
    requestId: boundedId,
    proposalId: boundedId,
    baseVersion: aiDocumentVersionSchema,
    summary: z.string().trim().min(1).max(10_000),
    operations: z
      .array(aiEditOperationSchema)
      .min(1)
      .max(AI_MAX_EDIT_OPERATIONS),
  })
  .strict()
  .superRefine((proposal, context) => {
    const hasFormatSelection = proposal.operations.some(
      (operation) => operation.type === "format_selection",
    );
    if (
      proposal.operations.some((operation) =>
        operation.type === "replace_selection" ||
        operation.type === "wrap_selection" ||
        operation.type === "replace_block_range" ||
        operation.type === "insert_math" ||
        operation.type === "upsert_summary") &&
      proposal.operations.length !== 1
    ) {
      context.addIssue({
        code: "custom",
        path: ["operations"],
        message:
          "replace_selection, wrap_selection, replace_block_range, insert_math, and upsert_summary must be the proposal's only operation",
      });
    }
    if (
      hasFormatSelection &&
      proposal.operations.some(
        (operation) => operation.type !== "format_selection",
      )
    ) {
      context.addIssue({
        code: "custom",
        path: ["operations"],
        message:
          "format_selection operations may be batched only with other format_selection operations",
      });
    }
    const formatOperationsBySourceKey = new Map<string, Array<{
      index: number;
      operation: Extract<
        (typeof proposal.operations)[number],
        { type: "format_selection" }
      >;
    }>>();
    proposal.operations.forEach((operation, index) => {
      if (operation.type !== "format_selection") {
        return;
      }
      const entries = formatOperationsBySourceKey.get(
        operation.target.sourceKey,
      ) ?? [];
      entries.push({ index, operation });
      formatOperationsBySourceKey.set(operation.target.sourceKey, entries);
    });
    formatOperationsBySourceKey.forEach((entries) => {
      entries.sort((left, right) =>
        left.operation.target.from - right.operation.target.from ||
        left.operation.target.to - right.operation.target.to
      );
      for (let index = 1; index < entries.length; index += 1) {
        const previous = entries[index - 1]!;
        const current = entries[index]!;
        if (current.operation.target.from < previous.operation.target.to) {
          context.addIssue({
            code: "custom",
            path: ["operations", current.index, "target"],
            message:
              `format target overlaps operations[${previous.index}].target in the base document`,
          });
        }
      }
    });
  });

export type AiEditProposal = z.infer<typeof aiEditProposalSchema>;
