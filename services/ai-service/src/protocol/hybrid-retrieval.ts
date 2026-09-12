import { z } from "zod";
import { aiDocumentVersionSchema } from "./lunar-ai-edit-v1.js";

export const AI_RETRIEVAL_PROTOCOL_VERSION = "lunar-ai-retrieval/v1" as const;
export const RETRIEVAL_UPLOAD_BATCH_CHUNKS = 256;

const boundedId = z.string().trim().min(1).max(256);

export const retrievalChunkSchema = z
  .object({
    chunkId: boundedId,
    tagName: z.string().trim().min(1).max(128),
    text: z.string().trim().min(1).max(250_000),
  })
  .strict();

export const retrievalIndexRequestSchema = z
  .object({
    protocolVersion: z.literal(AI_RETRIEVAL_PROTOCOL_VERSION),
    conversationId: boundedId,
    documentId: boundedId,
    baseVersion: aiDocumentVersionSchema,
    chunks: z.array(retrievalChunkSchema).min(1).max(100_000),
  })
  .strict()
  .superRefine((request, context) => {
    const chunkIds = new Set<string>();
    request.chunks.forEach((chunk, index) => {
      if (chunkIds.has(chunk.chunkId)) {
        context.addIssue({
          code: "custom",
          path: ["chunks", index, "chunkId"],
          message: "chunkId must be unique inside one retrieval index",
        });
      }
      chunkIds.add(chunk.chunkId);
    });
  });

const retrievalIndexIdentitySchema = z
  .object({
    protocolVersion: z.literal(AI_RETRIEVAL_PROTOCOL_VERSION),
    conversationId: boundedId,
    documentId: boundedId,
    baseVersion: aiDocumentVersionSchema,
  })
  .strict();

export const retrievalIndexStartRequestSchema = retrievalIndexIdentitySchema
  .extend({
    totalChunks: z.number().int().min(1).max(100_000),
  })
  .strict();

export const retrievalIndexBatchRequestSchema = z
  .object({
    protocolVersion: z.literal(AI_RETRIEVAL_PROTOCOL_VERSION),
    sequence: z.number().int().nonnegative().max(100_000),
    chunks: z
      .array(retrievalChunkSchema)
      .min(1)
      .max(RETRIEVAL_UPLOAD_BATCH_CHUNKS),
  })
  .strict();

export const retrievalIndexCommitRequestSchema = z
  .object({
    protocolVersion: z.literal(AI_RETRIEVAL_PROTOCOL_VERSION),
  })
  .strict();

export const retrievalSearchRequestSchema = z
  .object({
    protocolVersion: z.literal(AI_RETRIEVAL_PROTOCOL_VERSION),
    conversationId: boundedId,
    documentId: boundedId,
    baseVersion: aiDocumentVersionSchema,
    instruction: z.string().trim().min(1).max(20_000),
    limit: z.number().int().min(1).max(100).default(30),
  })
  .strict();

export const retrievalIndexResponseSchema = z
  .object({
    protocolVersion: z.literal(AI_RETRIEVAL_PROTOCOL_VERSION),
    indexId: boundedId,
    baseVersion: aiDocumentVersionSchema,
    chunkCount: z.number().int().nonnegative(),
  })
  .strict();

const retrievalHitSchema = z
  .object({
    chunkId: boundedId,
    rank: z.number().int().positive(),
    score: z.number().finite().nonnegative(),
    denseRank: z.number().int().positive().optional(),
    lexicalRank: z.number().int().positive().optional(),
  })
  .strict();

export const retrievalSearchResponseSchema = z
  .object({
    protocolVersion: z.literal(AI_RETRIEVAL_PROTOCOL_VERSION),
    indexId: boundedId,
    baseVersion: aiDocumentVersionSchema,
    hits: z.array(retrievalHitSchema).max(100),
  })
  .strict();

export type RetrievalChunk = z.infer<typeof retrievalChunkSchema>;
export type RetrievalIndexRequest = z.infer<typeof retrievalIndexRequestSchema>;
export type RetrievalIndexStartRequest = z.infer<
  typeof retrievalIndexStartRequestSchema
>;
export type RetrievalIndexBatchRequest = z.infer<
  typeof retrievalIndexBatchRequestSchema
>;
export type RetrievalIndexCommitRequest = z.infer<
  typeof retrievalIndexCommitRequestSchema
>;
export type RetrievalSearchRequest = z.infer<
  typeof retrievalSearchRequestSchema
>;
export type RetrievalIndexResponse = z.infer<
  typeof retrievalIndexResponseSchema
>;
export type RetrievalSearchResponse = z.infer<
  typeof retrievalSearchResponseSchema
>;
