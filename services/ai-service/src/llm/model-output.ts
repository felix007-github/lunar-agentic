import { z } from "zod";
import { AiProviderOutputError } from "../providers/provider.js";
import {
  AI_MAX_EDIT_OPERATIONS,
  AI_INLINE_FORMAT_TAG_NAMES,
  aiInlineFormatTagNameSchema,
  aiLiteralFormattingTargetScopeSchema,
} from "../protocol/lunar-ai-edit-v1.js";

const modelInlineFormatTagListSchema = z
  .array(aiInlineFormatTagNameSchema)
  .max(AI_INLINE_FORMAT_TAG_NAMES.length)
  .refine((tags) => new Set(tags).size === tags.length, {
    message: "inline format tags must not contain duplicates",
  });

const modelFormatSelectionSchema = z
  .object({
    kind: z.literal("format_selection"),
    addTags: modelInlineFormatTagListSchema,
    removeTags: modelInlineFormatTagListSchema,
    summary: z.string().trim().min(1).max(10_000),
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

const modelBatchEditSchema = z.discriminatedUnion("kind", [
  z
    .object({
      kind: z.literal("replace_candidate"),
      candidateId: z.string().trim().min(1).max(256),
      replacementText: z.string().max(1_000_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("set_math_candidate"),
      candidateId: z.string().trim().min(1).max(256),
      latex: z.string().max(1_000_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("format_candidate"),
      candidateId: z.string().trim().min(1).max(256),
      addTags: modelInlineFormatTagListSchema,
      removeTags: modelInlineFormatTagListSchema,
    })
    .strict()
    .superRefine((operation, context) => {
      if (operation.addTags.length + operation.removeTags.length === 0) {
        context.addIssue({
          code: "custom",
          path: ["addTags"],
          message: "format_candidate must add or remove at least one tag",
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
    }),
]);

const modelOutputSchema = z.discriminatedUnion("kind", [
  z
    .object({
      kind: z.literal("message"),
      message: z.string().trim().min(1).max(100_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("replace_selection"),
      replacementText: z.string().max(1_000_000),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  modelFormatSelectionSchema,
  z
    .object({
      kind: z.literal("replace_candidate"),
      candidateId: z.string().trim().min(1).max(256),
      replacementText: z.string().max(1_000_000),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("replace_all_text"),
      matchText: z.string().min(1).max(10_000),
      replacementText: z.string().max(1_000_000),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("set_math_latex"),
      latex: z.string().max(1_000_000),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("format_all_text"),
      matchText: z.string().min(1).max(10_000),
      targetScope: aiLiteralFormattingTargetScopeSchema.default("matches"),
      addTags: modelInlineFormatTagListSchema,
      removeTags: modelInlineFormatTagListSchema,
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict()
    .superRefine((operation, context) => {
      if (operation.addTags.length + operation.removeTags.length === 0) {
        context.addIssue({
          code: "custom",
          path: ["addTags"],
          message: "format_all_text must add or remove at least one tag",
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
    }),
  z
    .object({
      kind: z.literal("insert_math"),
      placement: z.enum(["before", "after"]),
      latex: z.string().min(1).max(1_000_000),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("document_summary"),
      title: z.string().trim().min(1).max(200),
      overview: z.string().trim().min(1).max(4_000),
      keyPoints: z.array(z.string().trim().min(1).max(1_000)).min(1).max(12),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("set_math_candidate"),
      candidateId: z.string().trim().min(1).max(256),
      latex: z.string().max(1_000_000),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
  z
    .object({
      kind: z.literal("edit_batch"),
      edits: z.array(modelBatchEditSchema).min(2).max(AI_MAX_EDIT_OPERATIONS),
      summary: z.string().trim().min(1).max(10_000),
    })
    .strict(),
]);

export type ModelOutput = z.infer<typeof modelOutputSchema>;
export type DocumentSummaryModelOutput = Extract<
  ModelOutput,
  { kind: "document_summary" }
>;

function unwrapJsonFence(value: string) {
  const match = /^```(?:json)?\s*([\s\S]*?)\s*```$/i.exec(value.trim());
  return match?.[1] ?? value.trim();
}

export function parseModelOutput(value: string): ModelOutput {
  try {
    return modelOutputSchema.parse(JSON.parse(unwrapJsonFence(value)));
  } catch {
    throw new AiProviderOutputError();
  }
}

function boundedPlainMessage(value: unknown) {
  if (typeof value !== "string") return undefined;
  const message = value
    .replace(/\u0000/g, "")
    .trim()
    .slice(0, 100_000)
    .trim();
  return message || undefined;
}

/**
 * A compatible gateway may answer greetings or explanatory questions with
 * plain text instead of the requested {kind:"message"} envelope. Treat only
 * those non-editing results as display text. JSON objects that claim an edit
 * kind still go through the strict schema and fail closed when malformed.
 */
export function parseModelOutputOrPlainMessage(value: string): ModelOutput {
  const unwrapped = unwrapJsonFence(value);
  try {
    const parsed: unknown = JSON.parse(unwrapped);
    const strictResult = modelOutputSchema.safeParse(parsed);
    if (strictResult.success) return strictResult.data;
    if (typeof parsed === "string") {
      const message = boundedPlainMessage(parsed);
      if (message) return { kind: "message", message };
    }
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      const candidate = parsed as Record<string, unknown>;
      if (
        (candidate.kind === undefined || candidate.kind === "message") &&
        typeof candidate.message === "string"
      ) {
        const message = boundedPlainMessage(candidate.message);
        if (message) return { kind: "message", message };
      }
    }
    throw new AiProviderOutputError();
  } catch (error) {
    if (error instanceof AiProviderOutputError) throw error;
    const message = boundedPlainMessage(unwrapped);
    if (!message) throw new AiProviderOutputError();
    if (/^[{[]/.test(message)) throw new AiProviderOutputError();
    return { kind: "message", message };
  }
}

function boundedSummaryText(value: unknown, maxCharacters: number) {
  if (typeof value !== "string") return undefined;
  const normalized = value.trim().slice(0, maxCharacters).trim();
  return normalized || undefined;
}

function jsonValueCandidates(value: string) {
  const unwrapped = unwrapJsonFence(value);
  const candidates = [unwrapped];
  const objectStart = unwrapped.indexOf("{");
  const objectEnd = unwrapped.lastIndexOf("}");
  if (objectStart >= 0 && objectEnd > objectStart) {
    const objectValue = unwrapped.slice(objectStart, objectEnd + 1);
    if (objectValue !== unwrapped) candidates.push(objectValue);
  }
  return candidates;
}

function normalizeStagedSummaryJson(value: unknown): DocumentSummaryModelOutput | undefined {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return undefined;
  }
  const root = value as Record<string, unknown>;
  const nestedCandidates = [
    root,
    root.documentSummary,
    root.document_summary,
    root.result,
  ];
  for (const candidateValue of nestedCandidates) {
    if (
      !candidateValue ||
      typeof candidateValue !== "object" ||
      Array.isArray(candidateValue)
    ) {
      continue;
    }
    const candidate = candidateValue as Record<string, unknown>;
    if (
      candidate.kind !== undefined &&
      candidate.kind !== "document_summary"
    ) {
      continue;
    }
    const overview = boundedSummaryText(candidate.overview, 4_000);
    const keyPointValues = candidate.keyPoints ?? candidate.key_points;
    if (!overview || !Array.isArray(keyPointValues)) continue;
    const keyPoints = keyPointValues
      .map((point) => boundedSummaryText(point, 1_000))
      .filter((point): point is string => Boolean(point))
      .slice(0, 12);
    if (!keyPoints.length) continue;
    return {
      kind: "document_summary",
      title: boundedSummaryText(candidate.title, 200) || "Content Summary",
      overview,
      keyPoints,
      summary: boundedSummaryText(candidate.summary, 10_000) ||
        "Generate or update the document summary",
    };
  }
  return undefined;
}

function normalizeStagedSummaryText(value: string): DocumentSummaryModelOutput | undefined {
  const lines = value
    .replace(/^```(?:json|markdown)?\s*|\s*```$/gi, "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  const keyPoints = lines
    .map((line) => /^(?:[-*•]|\d+[.)])\s+(.+)$/.exec(line)?.[1])
    .map((point) => boundedSummaryText(point, 1_000))
    .filter((point): point is string => Boolean(point))
    .slice(0, 12);
  if (!keyPoints.length) return undefined;
  const overview = boundedSummaryText(
    lines
      .filter((line) => (
        !/^(?:[-*•]|\d+[.)])\s+/.test(line) &&
        !/^#{1,6}\s+/.test(line) &&
        !/^(?:content\s+summary|key\s+points?)\s*:?\s*$/i.test(line)
      ))
      .map((line) => line.replace(/^overview\s*:\s*/i, ""))
      .join(" "),
    4_000,
  ) || keyPoints[0]!;
  return {
    kind: "document_summary",
    title: "Content Summary",
    overview,
    keyPoints,
    summary: "Generate or update the document summary",
  };
}

/**
 * Map/reduce summaries only consume overview and keyPoints. Some compatible
 * gateways omit display-only fields, use snake_case, wrap the object, add
 * provider metadata, or surround it with prose. Normalize those harmless
 * differences and bound oversized fields. A final plain-text heading/bullet
 * fallback is accepted because it still carries no source target or HTML.
 */
export function parseStagedDocumentSummaryOutput(
  value: string,
): DocumentSummaryModelOutput {
  for (const candidate of jsonValueCandidates(value)) {
    try {
      const result = normalizeStagedSummaryJson(JSON.parse(candidate));
      if (result) return result;
    } catch {
      // Try the next bounded representation before failing closed.
    }
  }
  const textResult = normalizeStagedSummaryText(value);
  if (textResult) return textResult;
  throw new AiProviderOutputError();
}
