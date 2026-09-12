import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { retrievalIndexRequestSchema } from "../src/protocol/hybrid-retrieval.js";
import { HybridRetrievalService } from "../src/retrieval/hybrid-retrieval-service.js";
import { RetrievalIndexUploadManager } from "../src/retrieval/index-upload-manager.js";
import {
  RetrievalIndexNotFoundError,
  type EmbeddingClient,
  type ReplaceVectorIndexInput,
  type VectorSearchHit,
  type VectorStore,
} from "../src/retrieval/types.js";

class SemanticFixtureEmbeddings implements EmbeddingClient {
  calls = 0;

  async embed(texts: readonly string[]): Promise<number[][]> {
    this.calls += 1;
    return texts.map((text) => {
      const normalized = text.toLocaleLowerCase();
      if (/revoke|licence|撤销|许可/.test(normalized)) {
        return [1, 0];
      }
      if (/section 116|appeal/.test(normalized)) {
        return [0, 1];
      }
      return [0.5, 0.5];
    });
  }
}

class MemoryVectorStore implements VectorStore {
  readonly indices = new Map<string, ReplaceVectorIndexInput>();

  async replaceIndex(input: ReplaceVectorIndexInput): Promise<void> {
    [...this.indices.entries()].forEach(([indexId, current]) => {
      if (current.ownerKey === input.ownerKey) {
        this.indices.delete(indexId);
      }
    });
    this.indices.set(input.indexId, input);
  }

  async search(
    indexId: string,
    vector: readonly number[],
    limit: number
  ): Promise<VectorSearchHit[]> {
    const index = this.indices.get(indexId);
    if (!index) {
      return [];
    }
    return index.chunks
      .map((chunk, chunkIndex) => ({
        chunkId: chunk.chunkId,
        score: (index.vectors[chunkIndex] || []).reduce(
          (sum, value, valueIndex) => sum + value * (vector[valueIndex] || 0),
          0
        ),
      }))
      .sort((left, right) => right.score - left.score)
      .slice(0, limit);
  }

  async loadChunks(indexId: string) {
    return [...(this.indices.get(indexId)?.chunks || [])];
  }
}

const indexRequest = {
  protocolVersion: "lunar-ai-retrieval/v1" as const,
  conversationId: "conversation-1",
  documentId: "document-1",
  baseVersion: { generation: 1, revision: 7 },
  chunks: [
    {
      chunkId: "retrieval-chunk-1",
      tagName: "p",
      text: "The Minister may revoke the licence after notice.",
    },
    {
      chunkId: "retrieval-chunk-2",
      tagName: "h2",
      text: "Section 116: Minister's decision on appeal.",
    },
    {
      chunkId: "retrieval-chunk-3",
      tagName: "p",
      text: "General interpretation and commencement provisions.",
    },
  ],
};

describe("hybrid retrieval", () => {
  it("assembles ordered idempotent upload batches before indexing", async () => {
    const service = new HybridRetrievalService(
      new SemanticFixtureEmbeddings(),
      new MemoryVectorStore()
    );
    const uploads = new RetrievalIndexUploadManager(service);
    const start = uploads.start({
      protocolVersion: "lunar-ai-retrieval/v1",
      conversationId: indexRequest.conversationId,
      documentId: indexRequest.documentId,
      baseVersion: indexRequest.baseVersion,
      totalChunks: indexRequest.chunks.length,
    });
    const phases: string[] = [];
    const unsubscribe = uploads.subscribe(start.uploadId, (progress) => {
      phases.push(progress.phase);
    });
    const firstBatch = {
      protocolVersion: "lunar-ai-retrieval/v1" as const,
      sequence: 0,
      chunks: indexRequest.chunks.slice(0, 2),
    };
    uploads.append(start.uploadId, firstBatch);
    uploads.append(start.uploadId, firstBatch);
    uploads.append(start.uploadId, {
      protocolVersion: "lunar-ai-retrieval/v1",
      sequence: 1,
      chunks: indexRequest.chunks.slice(2),
    });
    const result = await uploads.commit(start.uploadId);
    unsubscribe();

    assert.equal(result.chunkCount, 3);
    assert.deepEqual(phases, [
      "receiving",
      "receiving",
      "receiving",
      "indexing",
      "complete",
    ]);
  });

  it("uses multilingual dense retrieval for a Chinese instruction over English text", async () => {
    const service = new HybridRetrievalService(
      new SemanticFixtureEmbeddings(),
      new MemoryVectorStore()
    );
    await service.index(indexRequest);
    const result = await service.search({
      protocolVersion: "lunar-ai-retrieval/v1",
      conversationId: indexRequest.conversationId,
      documentId: indexRequest.documentId,
      baseVersion: indexRequest.baseVersion,
      instruction: "找到可以撤销许可证的条款",
      limit: 2,
    });
    assert.equal(result.hits[0]?.chunkId, "retrieval-chunk-1");
    assert.equal(result.hits[0]?.denseRank, 1);
  });

  it("reuses an already indexed source version without regenerating vectors", async () => {
    const embeddings = new SemanticFixtureEmbeddings();
    const service = new HybridRetrievalService(
      embeddings,
      new MemoryVectorStore()
    );

    const first = await service.index(indexRequest);
    const second = await service.index(indexRequest);

    assert.equal(first.indexId, second.indexId);
    assert.equal(embeddings.calls, 1);
  });

  it("fuses an exact legal reference from MiniSearch with dense ranking", async () => {
    const service = new HybridRetrievalService(
      new SemanticFixtureEmbeddings(),
      new MemoryVectorStore()
    );
    await service.index(indexRequest);
    const result = await service.search({
      protocolVersion: "lunar-ai-retrieval/v1",
      conversationId: indexRequest.conversationId,
      documentId: indexRequest.documentId,
      baseVersion: indexRequest.baseVersion,
      instruction: "Section 116 appeal",
      limit: 2,
    });
    assert.equal(result.hits[0]?.chunkId, "retrieval-chunk-2");
    assert.equal(result.hits[0]?.denseRank, 1);
    assert.equal(result.hits[0]?.lexicalRank, 1);
  });

  it("rebuilds the lexical index from vector-store payload after a restart", async () => {
    const store = new MemoryVectorStore();
    await new HybridRetrievalService(
      new SemanticFixtureEmbeddings(),
      store
    ).index(indexRequest);
    const restarted = new HybridRetrievalService(
      new SemanticFixtureEmbeddings(),
      store
    );
    const result = await restarted.search({
      protocolVersion: "lunar-ai-retrieval/v1",
      conversationId: indexRequest.conversationId,
      documentId: indexRequest.documentId,
      baseVersion: indexRequest.baseVersion,
      instruction: "Section 116 appeal",
      limit: 1,
    });
    assert.equal(result.hits[0]?.chunkId, "retrieval-chunk-2");
  });

  it("rejects a search bound to a source version that was never indexed", async () => {
    const service = new HybridRetrievalService(
      new SemanticFixtureEmbeddings(),
      new MemoryVectorStore()
    );
    await service.index(indexRequest);
    await assert.rejects(
      service.search({
        protocolVersion: "lunar-ai-retrieval/v1",
        conversationId: indexRequest.conversationId,
        documentId: indexRequest.documentId,
        baseVersion: { ...indexRequest.baseVersion, revision: 8 },
        instruction: "licence",
        limit: 1,
      }),
      RetrievalIndexNotFoundError
    );
  });

  it("invalidates the previous in-memory revision after reindexing", async () => {
    const service = new HybridRetrievalService(
      new SemanticFixtureEmbeddings(),
      new MemoryVectorStore()
    );
    await service.index(indexRequest);
    await service.index({
      ...indexRequest,
      baseVersion: { ...indexRequest.baseVersion, revision: 8 },
    });

    await assert.rejects(
      service.search({
        protocolVersion: "lunar-ai-retrieval/v1",
        conversationId: indexRequest.conversationId,
        documentId: indexRequest.documentId,
        baseVersion: indexRequest.baseVersion,
        instruction: "licence",
        limit: 1,
      }),
      RetrievalIndexNotFoundError
    );
  });

  it("rejects source coordinates at the retrieval protocol boundary", () => {
    const payload = structuredClone(indexRequest) as unknown as {
      chunks: Array<Record<string, unknown>>;
    };
    payload.chunks[0]!.sourceKey = "text:trusted-coordinate";
    assert.equal(retrievalIndexRequestSchema.safeParse(payload).success, false);
  });
});
