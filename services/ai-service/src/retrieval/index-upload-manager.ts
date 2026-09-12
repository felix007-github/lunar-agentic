import { createHash, randomUUID } from "node:crypto";
import {
  AI_RETRIEVAL_PROTOCOL_VERSION,
  type RetrievalChunk,
  type RetrievalIndexBatchRequest,
  type RetrievalIndexResponse,
  type RetrievalIndexStartRequest,
} from "../protocol/hybrid-retrieval.js";
import type { RetrievalService } from "./types.js";
import {
  RetrievalUnavailableError,
  RetrievalUploadConflictError,
  RetrievalUploadNotFoundError,
} from "./types.js";

export type RetrievalUploadPhase =
  | "receiving"
  | "indexing"
  | "complete"
  | "failed";

export type RetrievalUploadProgress = {
  protocolVersion: typeof AI_RETRIEVAL_PROTOCOL_VERSION;
  uploadId: string;
  phase: RetrievalUploadPhase;
  receivedChunks: number;
  totalChunks: number;
  message: string;
};

type UploadSession = {
  uploadId: string;
  request: RetrievalIndexStartRequest;
  phase: RetrievalUploadPhase;
  chunks: RetrievalChunk[];
  chunkIds: Set<string>;
  nextSequence: number;
  batchHashes: Map<number, string>;
  listeners: Set<(progress: RetrievalUploadProgress) => void>;
  updatedAt: number;
  result?: RetrievalIndexResponse;
  commitPromise: Promise<RetrievalIndexResponse> | undefined;
  errorMessage?: string;
};

const DEFAULT_UPLOAD_TTL_MS = 15 * 60_000;

function hashBatch(request: RetrievalIndexBatchRequest) {
  return createHash("sha256")
    .update(JSON.stringify(request.chunks))
    .digest("hex");
}

export class RetrievalIndexUploadManager {
  private readonly sessions = new Map<string, UploadSession>();

  constructor(
    private readonly retrieval: RetrievalService,
    private readonly uploadTtlMs = DEFAULT_UPLOAD_TTL_MS
  ) {}

  private pruneExpired() {
    const cutoff = Date.now() - this.uploadTtlMs;
    this.sessions.forEach((session, uploadId) => {
      if (session.updatedAt < cutoff && session.phase !== "indexing") {
        this.sessions.delete(uploadId);
      }
    });
  }

  private getSession(uploadId: string) {
    this.pruneExpired();
    const session = this.sessions.get(uploadId);
    if (!session) {
      throw new RetrievalUploadNotFoundError();
    }
    return session;
  }

  private snapshot(session: UploadSession): RetrievalUploadProgress {
    return {
      protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
      uploadId: session.uploadId,
      phase: session.phase,
      receivedChunks: session.chunks.length,
      totalChunks: session.request.totalChunks,
      message:
        session.phase === "receiving"
          ? `Received ${session.chunks.length} of ${session.request.totalChunks} chunks.`
          : session.phase === "indexing"
            ? "Generating embeddings and writing the staged retrieval index."
            : session.phase === "complete"
              ? "The retrieval index is ready."
              : session.errorMessage || "The retrieval index failed.",
    };
  }

  private emit(session: UploadSession) {
    const progress = this.snapshot(session);
    session.listeners.forEach((listener) => listener(progress));
  }

  start(request: RetrievalIndexStartRequest) {
    this.pruneExpired();
    if (this.retrieval.id === "unconfigured") {
      throw new RetrievalUnavailableError();
    }
    const uploadId = `upload-${randomUUID()}`;
    const session: UploadSession = {
      uploadId,
      request,
      phase: "receiving",
      chunks: [],
      chunkIds: new Set(),
      nextSequence: 0,
      batchHashes: new Map(),
      listeners: new Set(),
      updatedAt: Date.now(),
      commitPromise: undefined,
    };
    this.sessions.set(uploadId, session);
    return this.snapshot(session);
  }

  append(uploadId: string, request: RetrievalIndexBatchRequest) {
    const session = this.getSession(uploadId);
    if (session.phase !== "receiving") {
      throw new RetrievalUploadConflictError(
        "The retrieval upload is no longer accepting chunks."
      );
    }
    const batchHash = hashBatch(request);
    if (request.sequence < session.nextSequence) {
      if (session.batchHashes.get(request.sequence) === batchHash) {
        return this.snapshot(session);
      }
      throw new RetrievalUploadConflictError(
        "The retrieval upload sequence was already used with different chunks."
      );
    }
    if (request.sequence !== session.nextSequence) {
      throw new RetrievalUploadConflictError(
        `Expected retrieval upload sequence ${session.nextSequence}.`
      );
    }
    if (
      session.chunks.length + request.chunks.length >
      session.request.totalChunks
    ) {
      throw new RetrievalUploadConflictError(
        "The retrieval upload contains more chunks than declared."
      );
    }
    const nextChunkIds = new Set<string>();
    request.chunks.forEach((chunk) => {
      if (
        session.chunkIds.has(chunk.chunkId) ||
        nextChunkIds.has(chunk.chunkId)
      ) {
        throw new RetrievalUploadConflictError(
          `Duplicate retrieval chunkId ${chunk.chunkId}.`
        );
      }
      nextChunkIds.add(chunk.chunkId);
    });
    request.chunks.forEach((chunk) => {
      session.chunks.push(chunk);
      session.chunkIds.add(chunk.chunkId);
    });
    session.batchHashes.set(request.sequence, batchHash);
    session.nextSequence += 1;
    session.updatedAt = Date.now();
    this.emit(session);
    return this.snapshot(session);
  }

  async commit(uploadId: string, signal?: AbortSignal) {
    const session = this.getSession(uploadId);
    if (session.result) {
      return session.result;
    }
    if (session.commitPromise) {
      return session.commitPromise;
    }
    if (session.phase !== "receiving") {
      throw new RetrievalUploadConflictError(
        session.errorMessage || "The retrieval upload cannot be committed."
      );
    }
    if (session.chunks.length !== session.request.totalChunks) {
      throw new RetrievalUploadConflictError(
        `Received ${session.chunks.length} of ${session.request.totalChunks} chunks.`
      );
    }

    session.phase = "indexing";
    session.updatedAt = Date.now();
    this.emit(session);
    const promise = this.retrieval
      .index(
        {
          protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
          conversationId: session.request.conversationId,
          documentId: session.request.documentId,
          baseVersion: session.request.baseVersion,
          chunks: session.chunks,
        },
        signal
      )
      .then((result) => {
        session.result = result;
        session.phase = "complete";
        session.updatedAt = Date.now();
        this.emit(session);
        return result;
      })
      .catch((error: unknown) => {
        session.phase = "failed";
        session.errorMessage =
          error instanceof Error ? error.message : "The retrieval index failed.";
        session.updatedAt = Date.now();
        this.emit(session);
        throw error;
      })
      .finally(() => {
        session.commitPromise = undefined;
      });
    session.commitPromise = promise;
    return promise;
  }

  subscribe(
    uploadId: string,
    listener: (progress: RetrievalUploadProgress) => void
  ) {
    const session = this.getSession(uploadId);
    session.listeners.add(listener);
    listener(this.snapshot(session));
    return () => session.listeners.delete(listener);
  }
}
