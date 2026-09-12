import { createHash } from "node:crypto";
import MiniSearch from "minisearch";
import {
  AI_RETRIEVAL_PROTOCOL_VERSION,
  type RetrievalChunk,
  type RetrievalIndexRequest,
  type RetrievalIndexResponse,
  type RetrievalSearchRequest,
  type RetrievalSearchResponse,
} from "../protocol/hybrid-retrieval.js";
import type { AiDocumentVersion } from "../protocol/lunar-ai-edit-v1.js";
import {
  RetrievalIndexNotFoundError,
  type EmbeddingClient,
  type RetrievalService,
  type VectorStore,
} from "./types.js";

type LexicalDocument = RetrievalChunk & { id: string };

type CachedIndex = {
  chunksById: ReadonlyMap<string, RetrievalChunk>;
  miniSearch: MiniSearch<LexicalDocument>;
};

function createOwnerKey(conversationId: string, documentId: string) {
  return createHash("sha256")
    .update(conversationId)
    .update("\0")
    .update(documentId)
    .digest("hex");
}

export function createRetrievalIndexId(
  conversationId: string,
  documentId: string,
  version: AiDocumentVersion
) {
  return createHash("sha256")
    .update(createOwnerKey(conversationId, documentId))
    .update("\0")
    .update(String(version.generation))
    .update("\0")
    .update(String(version.revision))
    .digest("hex");
}

function tokenize(text: string) {
  const normalized = text.normalize("NFKC").toLocaleLowerCase();
  const words = normalized.match(/[\p{L}\p{N}]+/gu) || [];
  const tokens: string[] = [];
  words.forEach((word) => {
    tokens.push(word);
    if (/\p{Script=Han}/u.test(word)) {
      const characters = [...word];
      tokens.push(...characters);
      for (let index = 0; index + 1 < characters.length; index += 1) {
        tokens.push(`${characters[index]}${characters[index + 1]}`);
      }
    }
  });
  return tokens;
}

function createLexicalIndex(chunks: readonly RetrievalChunk[]): CachedIndex {
  const miniSearch = new MiniSearch<LexicalDocument>({
    idField: "id",
    fields: ["text", "tagName"],
    storeFields: ["chunkId"],
    tokenize,
  });
  miniSearch.addAll(chunks.map((chunk) => ({ ...chunk, id: chunk.chunkId })));
  return {
    miniSearch,
    chunksById: new Map(chunks.map((chunk) => [chunk.chunkId, chunk])),
  };
}

export class HybridRetrievalService implements RetrievalService {
  readonly id = "qdrant-minisearch-rrf";
  private readonly cache = new Map<string, CachedIndex>();
  private readonly activeIndexByOwner = new Map<string, string>();

  constructor(
    private readonly embeddings: EmbeddingClient,
    private readonly vectors: VectorStore
  ) {}

  async index(
    request: RetrievalIndexRequest,
    signal?: AbortSignal
  ): Promise<RetrievalIndexResponse> {
    const indexId = createRetrievalIndexId(
      request.conversationId,
      request.documentId,
      request.baseVersion
    );
    const ownerKey = createOwnerKey(request.conversationId, request.documentId);
    if (
      this.activeIndexByOwner.get(ownerKey) === indexId &&
      this.cache.has(indexId)
    ) {
      return {
        protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
        indexId,
        baseVersion: request.baseVersion,
        chunkCount: request.chunks.length,
      };
    }
    const vectorValues = await this.embeddings.embed(
      request.chunks.map((chunk) => chunk.text),
      signal
    );
    await this.vectors.replaceIndex({
      ownerKey,
      indexId,
      documentId: request.documentId,
      baseVersion: request.baseVersion,
      chunks: request.chunks,
      vectors: vectorValues,
    });
    const previousIndexId = this.activeIndexByOwner.get(ownerKey);
    if (previousIndexId && previousIndexId !== indexId) {
      this.cache.delete(previousIndexId);
    }
    this.cache.set(indexId, createLexicalIndex(request.chunks));
    this.activeIndexByOwner.set(ownerKey, indexId);
    return {
      protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
      indexId,
      baseVersion: request.baseVersion,
      chunkCount: request.chunks.length,
    };
  }

  async search(
    request: RetrievalSearchRequest,
    signal?: AbortSignal
  ): Promise<RetrievalSearchResponse> {
    const indexId = createRetrievalIndexId(
      request.conversationId,
      request.documentId,
      request.baseVersion
    );
    let cached = this.cache.get(indexId);
    if (!cached) {
      const chunks = await this.vectors.loadChunks(indexId);
      if (!chunks.length) {
        throw new RetrievalIndexNotFoundError();
      }
      cached = createLexicalIndex(chunks);
      this.cache.set(indexId, cached);
    }

    const [queryVector] = await this.embeddings.embed(
      [request.instruction],
      signal
    );
    if (!queryVector) {
      throw new Error("The embedding provider did not return a query vector.");
    }
    const poolSize = Math.min(500, Math.max(50, request.limit * 4));
    const [denseHits, lexicalHits] = await Promise.all([
      this.vectors.search(indexId, queryVector, poolSize),
      Promise.resolve(
        cached.miniSearch
          .search(request.instruction, {
            boost: { text: 2, tagName: 0.25 },
            prefix: true,
            fuzzy: 0.1,
          })
          .slice(0, poolSize)
      ),
    ]);

    const fused = new Map<
      string,
      {
        score: number;
        denseRank?: number;
        lexicalRank?: number;
      }
    >();
    denseHits.forEach((hit, index) => {
      if (!cached?.chunksById.has(hit.chunkId)) {
        return;
      }
      fused.set(hit.chunkId, {
        score: 1 / (60 + index + 1),
        denseRank: index + 1,
      });
    });
    lexicalHits.forEach((hit, index) => {
      const chunkId = String(hit.id);
      if (!cached?.chunksById.has(chunkId)) {
        return;
      }
      const current = fused.get(chunkId) || { score: 0 };
      current.score += 1 / (60 + index + 1);
      current.lexicalRank = index + 1;
      fused.set(chunkId, current);
    });

    const hits = [...fused.entries()]
      .sort(
        (left, right) =>
          right[1].score - left[1].score || left[0].localeCompare(right[0])
      )
      .slice(0, request.limit)
      .map(([chunkId, hit], index) => ({
        chunkId,
        rank: index + 1,
        score: hit.score,
        ...(hit.denseRank ? { denseRank: hit.denseRank } : {}),
        ...(hit.lexicalRank ? { lexicalRank: hit.lexicalRank } : {}),
      }));

    return {
      protocolVersion: AI_RETRIEVAL_PROTOCOL_VERSION,
      indexId,
      baseVersion: request.baseVersion,
      hits,
    };
  }
}
