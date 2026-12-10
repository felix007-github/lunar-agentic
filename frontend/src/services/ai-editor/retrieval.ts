import { authenticatedFetch } from "../authenticated-fetch.mjs";
import type { AiDocumentVersion, AiRetrievalCatalog } from "../../editor/index";
import { AiEditTransportError } from "./transport";

export const AI_RETRIEVAL_PROTOCOL_VERSION = "lunar-ai-retrieval/v1" as const;

export type AiRetrievalHit = {
  chunkId: string;
  rank: number;
  score: number;
  denseRank?: number;
  lexicalRank?: number;
};

const AI_RETRIEVAL_CONTEXT_MIN_HITS = 4;
const AI_RETRIEVAL_CONTEXT_MAX_HITS = 12;
const AI_RETRIEVAL_CONTEXT_RELATIVE_SCORE = 0.72;

export function selectAiRetrievalContextHits(
  hits: readonly AiRetrievalHit[],
) {
  if (hits.length <= AI_RETRIEVAL_CONTEXT_MIN_HITS) {
    return [...hits];
  }
  const topScore = hits[0]?.score || 0;
  const strongHitCount = topScore > 0
    ? hits.filter(
        (hit) => hit.score >= topScore * AI_RETRIEVAL_CONTEXT_RELATIVE_SCORE,
      ).length
    : 0;
  const selectedCount = Math.min(
    AI_RETRIEVAL_CONTEXT_MAX_HITS,
    Math.max(AI_RETRIEVAL_CONTEXT_MIN_HITS, strongHitCount),
  );
  return hits.slice(0, selectedCount);
}

export type AiRetrievalIndexProgress = {
  phase: "uploading" | "indexing" | "complete" | "failed";
  completedChunks: number;
  totalChunks: number;
  message: string;
};

export type AiRetrievalTransport = {
  index(options: {
    conversationId: string;
    documentId: string;
    catalog: AiRetrievalCatalog;
    signal?: AbortSignal;
    onProgress?: (progress: AiRetrievalIndexProgress) => void;
  }): Promise<{ indexId: string; chunkCount: number }>;
  search(options: {
    conversationId: string;
    documentId: string;
    baseVersion: AiDocumentVersion;
    instruction: string;
    limit: number;
    signal?: AbortSignal;
  }): Promise<readonly AiRetrievalHit[]>;
};

const RETRIEVAL_UPLOAD_BATCH_CHUNKS = 256;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function versionsEqual(left: unknown, right: AiDocumentVersion) {
  return isRecord(left) && left.generation === right.generation && left.revision === right.revision;
}

function parseUploadProgress(value: unknown): AiRetrievalIndexProgress | undefined {
  if (
    !isRecord(value) ||
    value.protocolVersion !== AI_RETRIEVAL_PROTOCOL_VERSION ||
    typeof value.phase !== "string" ||
    typeof value.receivedChunks !== "number" ||
    typeof value.totalChunks !== "number" ||
    typeof value.message !== "string"
  ) {
    return undefined;
  }
  const phase =
    value.phase === "receiving"
      ? "uploading"
      : value.phase === "indexing" ||
          value.phase === "complete" ||
          value.phase === "failed"
        ? value.phase
        : undefined;
  return phase
    ? {
        phase,
        completedChunks: value.receivedChunks,
        totalChunks: value.totalChunks,
        message: value.message,
      }
    : undefined;
}

async function postJson(endpoint: string, body: unknown, signal?: AbortSignal) {
  let response: Response;
  try {
    response = await authenticatedFetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new AiEditTransportError(
      "request-failed",
      error instanceof Error ? error.message : "AI 检索服务请求失败。",
    );
  }
  if (!response.ok) {
    let message = response.statusText || `HTTP ${response.status}`;
    try {
      const payload: unknown = await response.json();
      if (
        isRecord(payload) &&
        isRecord(payload.error) &&
        typeof payload.error.message === "string"
      ) {
        message = payload.error.message;
      }
    } catch {
      // Keep the bounded status message.
    }
    throw new AiEditTransportError(
      "request-failed",
      `AI 检索服务请求失败：${response.status} ${message}`,
    );
  }
  try {
    return (await response.json()) as unknown;
  } catch {
    throw new AiEditTransportError("invalid-response", "AI 检索服务没有返回有效的 JSON。");
  }
}

export function createHttpAiRetrievalTransport(endpoint: string): AiRetrievalTransport {
  const baseEndpoint = endpoint.replace(/\/+$/, "");
  return {
    async index(options) {
      const startPayload = await postJson(
        `${baseEndpoint}/index/start`,
        {
          protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
          conversationId: options.conversationId,
          documentId: options.documentId,
          baseVersion: options.catalog.baseVersion,
          totalChunks: options.catalog.chunks.length,
        },
        options.signal,
      );
      if (
        !isRecord(startPayload) ||
        startPayload.protocolVersion !== AI_RETRIEVAL_PROTOCOL_VERSION ||
        typeof startPayload.uploadId !== "string"
      ) {
        throw new AiEditTransportError(
          "invalid-response",
          "AI 检索服务没有创建有效的分批上传会话。",
        );
      }
      const uploadId = startPayload.uploadId;
      const uploadEndpoint = `${baseEndpoint}/index/${encodeURIComponent(uploadId)}`;
      let latestProgressRank = -1;
      let latestCompletedChunks = 0;
      const reportProgress = (progress: AiRetrievalIndexProgress) => {
        const rank =
          progress.phase === "uploading"
            ? 0
            : progress.phase === "indexing"
              ? 1
              : 2;
        if (
          rank < latestProgressRank ||
          (rank === latestProgressRank &&
            progress.completedChunks < latestCompletedChunks)
        ) {
          return;
        }
        latestProgressRank = rank;
        latestCompletedChunks = progress.completedChunks;
        options.onProgress?.(progress);
      };
      let progressEvents: EventSource | undefined;
      if (options.onProgress && typeof EventSource !== "undefined") {
        progressEvents = new EventSource(`${uploadEndpoint}/events`);
        progressEvents.addEventListener("progress", (event) => {
          try {
            const progress = parseUploadProgress(
              JSON.parse((event as MessageEvent<string>).data),
            );
            if (progress) {
              reportProgress(progress);
            }
          } catch {
            // The batch responses remain the authoritative progress fallback.
          }
        });
      }

      try {
        for (
          let offset = 0, sequence = 0;
          offset < options.catalog.chunks.length;
          offset += RETRIEVAL_UPLOAD_BATCH_CHUNKS, sequence += 1
        ) {
          const chunks = options.catalog.chunks
            .slice(offset, offset + RETRIEVAL_UPLOAD_BATCH_CHUNKS)
            .map((chunk) => ({
              chunkId: chunk.chunkId,
              tagName: chunk.tagName,
              text: chunk.text,
            }));
          const batchPayload = await postJson(
            `${uploadEndpoint}/batch`,
            {
              protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
              sequence,
              chunks,
            },
            options.signal,
          );
          const progress = parseUploadProgress(batchPayload);
          if (!progress) {
            throw new AiEditTransportError(
              "invalid-response",
              "AI 检索服务返回了无效的分批上传进度。",
            );
          }
          reportProgress(progress);
        }

        const payload = await postJson(
          `${uploadEndpoint}/commit`,
          { protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION },
          options.signal,
        );
        if (
          !isRecord(payload) ||
          payload.protocolVersion !== AI_RETRIEVAL_PROTOCOL_VERSION ||
          typeof payload.indexId !== "string" ||
          typeof payload.chunkCount !== "number" ||
          !versionsEqual(payload.baseVersion, options.catalog.baseVersion)
        ) {
          throw new AiEditTransportError(
            "invalid-response",
            "AI 检索索引响应与当前文档版本不匹配。",
          );
        }
        reportProgress({
          phase: "complete",
          completedChunks: payload.chunkCount,
          totalChunks: options.catalog.chunks.length,
          message: "检索索引已完成。",
        });
        return { indexId: payload.indexId, chunkCount: payload.chunkCount };
      } finally {
        progressEvents?.close();
      }
    },

    async search(options) {
      const payload = await postJson(
        `${baseEndpoint}/search`,
        {
          protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
          conversationId: options.conversationId,
          documentId: options.documentId,
          baseVersion: options.baseVersion,
          instruction: options.instruction,
          limit: options.limit,
        },
        options.signal,
      );
      if (
        !isRecord(payload) ||
        payload.protocolVersion !== AI_RETRIEVAL_PROTOCOL_VERSION ||
        !versionsEqual(payload.baseVersion, options.baseVersion) ||
        !Array.isArray(payload.hits)
      ) {
        throw new AiEditTransportError("invalid-response", "AI 检索结果与当前文档版本不匹配。");
      }
      return payload.hits.map((hit) => {
        if (
          !isRecord(hit) ||
          typeof hit.chunkId !== "string" ||
          typeof hit.rank !== "number" ||
          typeof hit.score !== "number"
        ) {
          throw new AiEditTransportError("invalid-response", "AI 检索服务返回了无效的命中项。");
        }
        return {
          chunkId: hit.chunkId,
          rank: hit.rank,
          score: hit.score,
          ...(typeof hit.denseRank === "number" ? { denseRank: hit.denseRank } : {}),
          ...(typeof hit.lexicalRank === "number" ? { lexicalRank: hit.lexicalRank } : {}),
        };
      });
    },
  };
}
