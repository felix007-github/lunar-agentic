import { z } from "zod";
import {
  AI_INLINE_FORMAT_TAG_NAMES,
  AI_MAX_EDIT_OPERATIONS,
} from "./constants.js";

export const boundedId = z.string().trim().min(1).max(256);
export const sourceKey = z.string().trim().min(1).max(512);
export const sourceText = z.string().max(1_000_000);
export const aiInlineFormatTagNameSchema = z.enum(AI_INLINE_FORMAT_TAG_NAMES);
export const aiLiteralFormattingTargetScopeSchema = z.enum([
  "matches",
  "containing-blocks",
]);
/** @deprecated Use aiInlineFormatTagNameSchema with format_selection. */
export const aiInlineWrapTagNameSchema = aiInlineFormatTagNameSchema;

export const aiInlineFormatTagListSchema = z
  .array(aiInlineFormatTagNameSchema)
  .max(AI_INLINE_FORMAT_TAG_NAMES.length)
  .refine((tags) => new Set(tags).size === tags.length, {
    message: "inline format tags must not contain duplicates",
  });

export const aiDocumentVersionSchema = z
  .object({
    generation: z.number().int().nonnegative(),
    revision: z.number().int().nonnegative(),
  })
  .strict();

export const aiSourceAttributeSchema = z
  .object({
    name: z.string().min(1).max(512),
    value: sourceText,
    namespace: z.string().max(512).optional(),
    prefix: z.string().max(512).optional(),
  })
  .strict();

export const aiSourceNodeKindSchema = z.enum([
  "root",
  "element",
  "text",
  "comment",
  "doctype",
]);

export const aiSourceNodeContextSchema = z
  .object({
    sourceKey,
    kind: aiSourceNodeKindSchema,
    parentSourceKey: sourceKey.optional(),
    tagName: z.string().min(1).max(256).optional(),
    attributes: z.array(aiSourceAttributeSchema).max(256).optional(),
    text: sourceText.optional(),
    html: sourceText.optional(),
  })
  .strict();

export const aiTextRangeAnchorSchema = z
  .object({
    sourceKey,
    from: z.number().int().nonnegative(),
    to: z.number().int().nonnegative(),
    expectedText: sourceText,
  })
  .strict()
  .superRefine((range, context) => {
    if (range.to < range.from) {
      context.addIssue({
        code: "custom",
        path: ["to"],
        message: "to must be greater than or equal to from",
      });
    }
    if (range.expectedText.length !== range.to - range.from) {
      context.addIssue({
        code: "custom",
        path: ["expectedText"],
        message: "expectedText length must equal the UTF-16 target range length",
      });
    }
  });

export const aiMultiTextRangeAnchorSchema = z
  .object({
    sourceUnitKey: sourceKey,
    ranges: z.array(aiTextRangeAnchorSchema).min(2).max(AI_MAX_EDIT_OPERATIONS),
    expectedText: sourceText,
  })
  .strict();

export const aiMultiBlockTextRangeAnchorSchema = z
  .object({
    parentSourceKey: sourceKey,
    sourceUnitKeys: z
      .array(sourceKey)
      .min(2)
      .max(AI_MAX_EDIT_OPERATIONS)
      .refine((keys) => new Set(keys).size === keys.length, {
        message: "sourceUnitKeys must not contain duplicates",
      }),
    start: aiTextRangeAnchorSchema,
    end: aiTextRangeAnchorSchema,
    expectedText: sourceText,
  })
  .strict();

export const aiMathNodeAnchorSchema = z
  .object({
    sourceKey,
    expectedTagName: z.enum(["span", "p"]),
    expectedDisplay: z.enum(["inline", "block"]),
    expectedLatex: sourceText,
  })
  .strict()
  .superRefine((target, context) => {
    const expectedTagName = target.expectedDisplay === "inline" ? "span" : "p";
    if (target.expectedTagName !== expectedTagName) {
      context.addIssue({
        code: "custom",
        path: ["expectedTagName"],
        message: `${target.expectedDisplay} math must use a ${expectedTagName} element`,
      });
    }
  });

export const aiMathEditCandidateSchema = z
  .object({
    candidateId: boundedId,
    display: z.enum(["inline", "block"]),
    latex: sourceText,
    target: aiMathNodeAnchorSchema,
  })
  .strict()
  .superRefine((candidate, context) => {
    if (
      candidate.display !== candidate.target.expectedDisplay ||
      candidate.latex !== candidate.target.expectedLatex
    ) {
      context.addIssue({
        code: "custom",
        path: ["target"],
        message: "math candidate content must match its trusted target",
      });
    }
  });

export const aiSelectionSchema = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("none") }).strict(),
  z
    .object({
      kind: z.literal("text"),
      range: aiTextRangeAnchorSchema,
    })
    .strict(),
  z
    .object({
      kind: z.literal("multi_text"),
      target: aiMultiTextRangeAnchorSchema,
    })
    .strict(),
  z
    .object({
      kind: z.literal("multi_block_text"),
      target: aiMultiBlockTextRangeAnchorSchema,
    })
    .strict(),
  z
    .object({
      kind: z.literal("math"),
      target: aiMathNodeAnchorSchema,
    })
    .strict(),
  z
    .object({
      kind: z.literal("node"),
      sourceKey,
      expectedKind: aiSourceNodeKindSchema,
      expectedTagName: z.string().min(1).max(256).optional(),
    })
    .strict(),
]);

export const aiDocumentOutlineItemSchema = z
  .object({
    sourceKey,
    level: z.number().int().min(1).max(6),
    title: z.string().max(10_000),
  })
  .strict();

export type AiDocumentVersion = z.infer<typeof aiDocumentVersionSchema>;
