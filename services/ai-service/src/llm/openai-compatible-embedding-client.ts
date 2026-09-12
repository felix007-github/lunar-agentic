import OpenAI from "openai";
import type { EmbeddingClient } from "../retrieval/types.js";

export type OpenAiCompatibleEmbeddingClientOptions = {
  endpoint: string;
  apiKey: string;
  model: string;
  timeoutMs: number;
  maxRetries: number;
  batchSize: number;
  fetch?: typeof fetch;
};

export class OpenAiCompatibleEmbeddingClient implements EmbeddingClient {
  private readonly client: OpenAI;
  private readonly model: string;
  private readonly batchSize: number;

  constructor(options: OpenAiCompatibleEmbeddingClientOptions) {
    this.model = options.model;
    this.batchSize = options.batchSize;
    this.client = new OpenAI({
      apiKey: options.apiKey,
      baseURL: options.endpoint.replace(/\/+$/, ""),
      timeout: options.timeoutMs,
      maxRetries: options.maxRetries,
      ...(options.fetch ? { fetch: options.fetch } : {}),
    });
  }

  async embed(
    texts: readonly string[],
    signal?: AbortSignal
  ): Promise<number[][]> {
    const vectors: number[][] = [];
    for (let offset = 0; offset < texts.length; offset += this.batchSize) {
      const input = texts.slice(offset, offset + this.batchSize);
      const response = await this.client.embeddings.create(
        { model: this.model, input: [...input], encoding_format: "float" },
        signal ? { signal } : undefined
      );
      const batch = [...response.data]
        .sort((left, right) => left.index - right.index)
        .map((item) => item.embedding);
      if (batch.length !== input.length) {
        throw new Error("The embedding provider returned an incomplete batch.");
      }
      vectors.push(...batch);
    }

    const dimensions = vectors[0]?.length;
    if (
      texts.length !== vectors.length ||
      !dimensions ||
      vectors.some(
        (vector) =>
          vector.length !== dimensions ||
          vector.some((value) => !Number.isFinite(value))
      )
    ) {
      throw new Error("The embedding provider returned invalid vectors.");
    }
    return vectors;
  }
}
