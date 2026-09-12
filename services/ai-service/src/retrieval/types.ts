import type { AiDocumentVersion } from "../protocol/lunar-ai-edit-v1.js";
import type {
  RetrievalChunk,
  RetrievalIndexRequest,
  RetrievalIndexResponse,
  RetrievalSearchRequest,
  RetrievalSearchResponse,
} from "../protocol/hybrid-retrieval.js";

export interface EmbeddingClient {
  embed(texts: readonly string[], signal?: AbortSignal): Promise<number[][]>;
}

export type VectorSearchHit = {
  chunkId: string;
  score: number;
};

export type ReplaceVectorIndexInput = {
  ownerKey: string;
  indexId: string;
  documentId: string;
  baseVersion: AiDocumentVersion;
  chunks: readonly RetrievalChunk[];
  vectors: readonly (readonly number[])[];
};

export interface VectorStore {
  replaceIndex(input: ReplaceVectorIndexInput): Promise<void>;
  search(
    indexId: string,
    vector: readonly number[],
    limit: number
  ): Promise<VectorSearchHit[]>;
  loadChunks(indexId: string): Promise<RetrievalChunk[]>;
}

export interface RetrievalService {
  readonly id: string;
  index(
    request: RetrievalIndexRequest,
    signal?: AbortSignal
  ): Promise<RetrievalIndexResponse>;
  search(
    request: RetrievalSearchRequest,
    signal?: AbortSignal
  ): Promise<RetrievalSearchResponse>;
}

export class RetrievalUnavailableError extends Error {
  constructor(message = "Hybrid retrieval is not configured.") {
    super(message);
    this.name = "RetrievalUnavailableError";
  }
}

export class RetrievalIndexNotFoundError extends Error {
  constructor(message = "The retrieval index is unavailable or stale.") {
    super(message);
    this.name = "RetrievalIndexNotFoundError";
  }
}

export class RetrievalUploadNotFoundError extends Error {
  constructor(message = "The retrieval upload session is unavailable or expired.") {
    super(message);
    this.name = "RetrievalUploadNotFoundError";
  }
}

export class RetrievalUploadConflictError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "RetrievalUploadConflictError";
  }
}

export class UnconfiguredRetrievalService implements RetrievalService {
  readonly id = "unconfigured";

  async index(): Promise<never> {
    throw new RetrievalUnavailableError();
  }

  async search(): Promise<never> {
    throw new RetrievalUnavailableError();
  }
}
