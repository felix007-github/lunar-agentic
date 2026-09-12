import { z } from "zod";
import {
  AI_DOCUMENT_STRUCTURE_BLOCK_KINDS,
  AI_DOCUMENT_STRUCTURE_VERSION,
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
  AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
  AI_MAX_EDIT_OPERATIONS,
  AI_MAX_TRUNCATED_SOURCE_KEYS,
} from "./constants.js";
import {
  aiDocumentOutlineItemSchema,
  aiInlineFormatTagListSchema,
  aiLiteralFormattingTargetScopeSchema,
  aiMathEditCandidateSchema,
  aiSelectionSchema,
  aiSourceNodeContextSchema,
  aiTextRangeAnchorSchema,
  boundedId,
  sourceKey,
  sourceText,
} from "./primitives.js";

export const aiDocumentStructureBlockSchema = z
  .object({
    blockId: boundedId,
    kind: z.enum(AI_DOCUMENT_STRUCTURE_BLOCK_KINDS),
    tagName: z.string().min(1).max(256),
    parentId: boundedId.optional(),
    sectionPath: z.array(boundedId).max(6).optional(),
    text: sourceText.optional(),
    level: z.number().int().min(1).max(6).optional(),
    ordered: z.boolean().optional(),
    depth: z.number().int().min(1).max(128).optional(),
    ordinal: z.number().int().min(1).max(1_000_000).optional(),
    rowIndex: z.number().int().min(1).max(1_000_000).optional(),
    columnIndex: z.number().int().min(1).max(1_000_000).optional(),
    header: z.boolean().optional(),
    rowSpan: z.number().int().min(2).max(1_000).optional(),
    columnSpan: z.number().int().min(2).max(1_000).optional(),
    display: z.enum(["inline", "block"]).optional(),
    latex: sourceText.optional(),
  })
  .strict()
  .superRefine((block, context) => {
    if (
      block.kind === "heading" &&
      (block.level === undefined || !block.text?.trim())
    ) {
      context.addIssue({
        code: "custom",
        path: ["level"],
        message: "heading blocks require text and a heading level",
      });
    }
    if (
      block.kind === "math" &&
      (block.display === undefined || block.latex === undefined)
    ) {
      context.addIssue({
        code: "custom",
        path: ["latex"],
        message: "math blocks require display and LaTeX fields",
      });
    }
  });

export const aiDocumentStructureSchema = z
  .object({
    version: z.literal(AI_DOCUMENT_STRUCTURE_VERSION),
    blocks: z
      .array(aiDocumentStructureBlockSchema)
      .max(AI_MAX_DOCUMENT_STRUCTURE_BLOCKS),
    truncated: z.boolean(),
  })
  .strict()
  .superRefine((structure, context) => {
    const blocksById = new Map<string, (typeof structure.blocks)[number]>();
    structure.blocks.forEach((block, index) => {
      if (blocksById.has(block.blockId)) {
        context.addIssue({
          code: "custom",
          path: ["blocks", index, "blockId"],
          message: "semantic block ids must not contain duplicates",
        });
      }
      if (block.parentId && !blocksById.has(block.parentId)) {
        context.addIssue({
          code: "custom",
          path: ["blocks", index, "parentId"],
          message: "semantic block parent must precede its child",
        });
      }
      block.sectionPath?.forEach((headingId, headingIndex) => {
        if (blocksById.get(headingId)?.kind !== "heading") {
          context.addIssue({
            code: "custom",
            path: ["blocks", index, "sectionPath", headingIndex],
            message: "section paths may reference only preceding headings",
          });
        }
      });
      blocksById.set(block.blockId, block);
    });
  });

export const aiDocumentSummaryPartSchema = z
  .object({
    chunkIndex: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
    totalChunks: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
    overview: z.string().trim().min(1).max(4_000),
    keyPoints: z.array(z.string().trim().min(1).max(1_000)).min(1).max(12),
  })
  .strict();

export const aiDocumentSummaryPartsSchema = z
  .array(aiDocumentSummaryPartSchema)
  .min(1)
  .max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS)
  .superRefine((parts, context) => {
    parts.forEach((part, index) => {
      if (
        part.chunkIndex !== index + 1 ||
        part.totalChunks !== parts.length
      ) {
        context.addIssue({
          code: "custom",
          path: [index, "chunkIndex"],
          message: "summary parts must be complete and ordered",
        });
      }
    });
  });

export const aiSummaryChunkDescriptorSchema = z
  .object({
    chunkIndex: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
    totalChunks: z.number().int().min(1).max(AI_MAX_DOCUMENT_SUMMARY_CHUNKS),
  })
  .strict()
  .refine((chunk) => chunk.chunkIndex <= chunk.totalChunks, {
    message: "summary chunk index must not exceed total chunks",
  });

export const aiDocumentEditCandidateSchema = z
  .object({
    candidateId: boundedId,
    tagName: z.string().min(1).max(256),
    text: z.string().min(1).max(1_000_000),
    blockText: z.string().min(1).max(1_000_000).optional(),
    target: aiTextRangeAnchorSchema,
  })
  .strict()
  .superRefine((candidate, context) => {
    if (candidate.target.expectedText !== candidate.text) {
      context.addIssue({
        code: "custom",
        path: ["target", "expectedText"],
        message: "candidate text must match its trusted target text",
      });
    }
  });

export const aiEditorContextBudgetSchema = z
  .object({
    maxContentCharacters: z
      .number()
      .int()
      .nonnegative()
      .max(AI_MAX_CONTEXT_CONTENT_CHARACTERS),
    usedContentCharacters: z
      .number()
      .int()
      .nonnegative()
      .max(AI_MAX_CONTEXT_CONTENT_CHARACTERS),
    truncated: z.boolean(),
    omittedNearbyNodeCount: z.number().int().nonnegative().max(1_000),
    truncatedSourceKeys: z.array(sourceKey).max(AI_MAX_TRUNCATED_SOURCE_KEYS),
  })
  .strict()
  .superRefine((budget, context) => {
    if (budget.usedContentCharacters > budget.maxContentCharacters) {
      context.addIssue({
        code: "custom",
        path: ["usedContentCharacters"],
        message: "usedContentCharacters must not exceed maxContentCharacters",
      });
    }
  });

export const aiEditorContextSchema = z
  .object({
    selection: aiSelectionSchema,
    documentStructure: aiDocumentStructureSchema.optional(),
    documentSummaryParts: aiDocumentSummaryPartsSchema.optional(),
    mathEditCandidates: z
      .array(aiMathEditCandidateSchema)
      .min(1)
      .max(AI_MAX_EDIT_OPERATIONS)
      .refine(
        (candidates) =>
          new Set(candidates.map((candidate) => candidate.candidateId)).size ===
          candidates.length,
        { message: "math candidate ids must not contain duplicates" },
      )
      .optional(),
    mathEditCandidatesTruncated: z.boolean().optional(),
    focusNode: aiSourceNodeContextSchema.optional(),
    ancestors: z.array(aiSourceNodeContextSchema).max(128).optional(),
    nearbyNodes: z.array(aiSourceNodeContextSchema).max(128).optional(),
    outline: z.array(aiDocumentOutlineItemSchema).max(1_000).optional(),
    outlineTruncated: z.boolean().optional(),
    editCandidates: z
      .array(aiDocumentEditCandidateSchema)
      .max(AI_MAX_DOCUMENT_EDIT_CANDIDATES)
      .refine(
        (candidates) =>
          new Set(candidates.map((candidate) => candidate.candidateId)).size ===
          candidates.length,
        { message: "edit candidate ids must not contain duplicates" },
      )
      .optional(),
    editCandidatesTruncated: z.boolean().optional(),
    editCandidatesCompleteForLiteral: z
      .object({
        matchText: z.string().min(1).max(1_000_000),
        replacementText: sourceText,
      })
      .strict()
      .optional(),
    editCandidatesCompleteForLiteralFormatting: z
      .object({
        matchText: z.string().min(1).max(1_000_000),
        targetScope: aiLiteralFormattingTargetScopeSchema,
        addTags: aiInlineFormatTagListSchema,
        removeTags: aiInlineFormatTagListSchema,
      })
      .strict()
      .superRefine((operation, context) => {
        if (operation.addTags.length + operation.removeTags.length === 0) {
          context.addIssue({
            code: "custom",
            path: ["addTags"],
            message: "literal formatting must add or remove at least one tag",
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
        if (
          operation.addTags.includes("sup") &&
          operation.addTags.includes("sub")
        ) {
          context.addIssue({
            code: "custom",
            path: ["addTags"],
            message: "sup and sub cannot be added at the same time",
          });
        }
      })
      .optional(),
    budget: aiEditorContextBudgetSchema.optional(),
  })
  .strict()
  .superRefine((editorContext, context) => {
    if (
      editorContext.mathEditCandidates?.length &&
      editorContext.selection.kind === "math"
    ) {
      context.addIssue({
        code: "custom",
        path: ["mathEditCandidates"],
        message:
          "math candidates are not allowed with one directly selected math node",
      });
    }
    const candidateCharacters = (editorContext.editCandidates || []).reduce(
      (total, candidate) =>
        total + candidate.text.length + (candidate.blockText?.length || 0),
      0,
    );
    const structureCharacters = (
      editorContext.documentStructure?.blocks || []
    ).reduce(
      (total, block) => total + (block.text?.length || 0) +
        (block.latex?.length || 0),
      0,
    );
    const summaryPartCharacters = (
      editorContext.documentSummaryParts || []
    ).reduce(
      (total, part) => total + part.overview.length +
        part.keyPoints.reduce((subtotal, point) => subtotal + point.length, 0),
      0,
    );
    if (
      editorContext.budget &&
      candidateCharacters + structureCharacters + summaryPartCharacters >
        editorContext.budget.usedContentCharacters
    ) {
      context.addIssue({
        code: "custom",
        path: ["budget", "usedContentCharacters"],
        message:
          "context budget must include document candidate and structure content",
      });
    }
    if (
      editorContext.editCandidatesCompleteForLiteral !== undefined &&
      (
        editorContext.editCandidatesTruncated !== false ||
        editorContext.editCandidates === undefined
      )
    ) {
      context.addIssue({
        code: "custom",
        path: ["editCandidatesCompleteForLiteral"],
        message:
          "literal-complete candidates require an explicit complete candidate list",
      });
    }
    if (
      editorContext.editCandidatesCompleteForLiteralFormatting !== undefined &&
      (
        editorContext.editCandidatesTruncated !== false ||
        editorContext.editCandidates === undefined
      )
    ) {
      context.addIssue({
        code: "custom",
        path: ["editCandidatesCompleteForLiteralFormatting"],
        message:
          "literal-format-complete candidates require an explicit complete candidate list",
      });
    }
    if (
      editorContext.editCandidatesCompleteForLiteral !== undefined &&
      editorContext.editCandidatesCompleteForLiteralFormatting !== undefined
    ) {
      context.addIssue({
        code: "custom",
        path: ["editCandidatesCompleteForLiteralFormatting"],
        message: "literal replacement and formatting intents are mutually exclusive",
      });
    }
  });
