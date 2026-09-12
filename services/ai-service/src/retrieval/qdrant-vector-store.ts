import { createHash } from "node:crypto";
import { QdrantClient } from "@qdrant/js-client-rest";
import type { RetrievalChunk } from "../protocol/hybrid-retrieval.js";
import type {
  ReplaceVectorIndexInput,
  VectorSearchHit,
  VectorStore,
} from "./types.js";

export type QdrantVectorStoreOptions = {
  url: string;
  apiKey?: string;
  collection: string;
  timeoutMs: number;
};

function stablePointId(indexId: string, chunkId: string) {
  const hash = createHash("sha256")
    .update(indexId)
    .update("\0")
    .update(chunkId)
    .digest("hex")
    .slice(0, 32);
  const variant = ((Number.parseInt(hash[16] || "0", 16) & 0x3) | 0x8).toString(
    16
  );
  return `${hash.slice(0, 8)}-${hash.slice(8, 12)}-4${hash.slice(
    13,
    16
  )}-${variant}${hash.slice(17, 20)}-${hash.slice(20)}`;
}

function keywordFilter(key: string, value: string) {
  return { must: [{ key, match: { value } }] };
}

function payloadString(payload: unknown, key: string) {
  if (!payload || typeof payload !== "object") {
    return undefined;
  }
  const value = (payload as Record<string, unknown>)[key];
  return typeof value === "string" ? value : undefined;
}

export class QdrantVectorStore implements VectorStore {
  private readonly client: QdrantClient;
  private readonly collection: string;

  constructor(options: QdrantVectorStoreOptions) {
    this.collection = options.collection;
    this.client = new QdrantClient({
      url: options.url,
      timeout: options.timeoutMs,
      checkCompatibility: true,
      ...(options.apiKey ? { apiKey: options.apiKey } : {}),
    });
  }

  async replaceIndex(input: ReplaceVectorIndexInput): Promise<void> {
    const dimensions = input.vectors[0]?.length;
    if (!dimensions || input.vectors.length !== input.chunks.length) {
      throw new Error(
        "Qdrant index input has inconsistent chunks and vectors."
      );
    }

    const existence = await this.client.collectionExists(this.collection);
    if (!existence.exists) {
      await this.client.createCollection(this.collection, {
        vectors: { size: dimensions, distance: "Cosine" },
      });
      await Promise.all([
        this.client.createPayloadIndex(this.collection, {
          wait: true,
          field_name: "ownerKey",
          field_schema: "keyword",
        }),
        this.client.createPayloadIndex(this.collection, {
          wait: true,
          field_name: "indexId",
          field_schema: "keyword",
        }),
      ]);
    }

    await this.client.delete(this.collection, {
      wait: true,
      filter: keywordFilter("ownerKey", input.ownerKey),
    });

    const batchSize = 256;
    for (let offset = 0; offset < input.chunks.length; offset += batchSize) {
      const chunks = input.chunks.slice(offset, offset + batchSize);
      await this.client.upsert(this.collection, {
        wait: true,
        points: chunks.map((chunk, index) => ({
          id: stablePointId(input.indexId, chunk.chunkId),
          vector: [...(input.vectors[offset + index] || [])],
          payload: {
            ownerKey: input.ownerKey,
            indexId: input.indexId,
            documentId: input.documentId,
            generation: input.baseVersion.generation,
            revision: input.baseVersion.revision,
            chunkId: chunk.chunkId,
            tagName: chunk.tagName,
            text: chunk.text,
          },
        })),
      });
    }
  }

  async search(
    indexId: string,
    vector: readonly number[],
    limit: number
  ): Promise<VectorSearchHit[]> {
    const result = await this.client.query(this.collection, {
      query: [...vector],
      filter: keywordFilter("indexId", indexId),
      limit,
      with_payload: true,
      with_vector: false,
    });
    return result.points.flatMap((point) => {
      const chunkId = payloadString(point.payload, "chunkId");
      return chunkId ? [{ chunkId, score: point.score }] : [];
    });
  }

  async loadChunks(indexId: string): Promise<RetrievalChunk[]> {
    const chunks: RetrievalChunk[] = [];
    let offset: string | number | undefined;
    do {
      const result = await this.client.scroll(this.collection, {
        filter: keywordFilter("indexId", indexId),
        limit: 256,
        with_payload: true,
        with_vector: false,
        ...(offset === undefined ? {} : { offset }),
      });
      result.points.forEach((point) => {
        const chunkId = payloadString(point.payload, "chunkId");
        const tagName = payloadString(point.payload, "tagName");
        const text = payloadString(point.payload, "text");
        if (chunkId && tagName && text) {
          chunks.push({ chunkId, tagName, text });
        }
      });
      offset =
        typeof result.next_page_offset === "string" ||
        typeof result.next_page_offset === "number"
          ? result.next_page_offset
          : undefined;
    } while (offset !== undefined);
    return chunks;
  }
}
