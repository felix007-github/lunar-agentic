import { setTimeout as delay } from "node:timers/promises";
import type { EmbeddingClient } from "../retrieval/types.js";

export type ModelServingEmbeddingClientOptions = {
  endpoint: string;
  apiKey?: string | undefined;
  model: string;
  timeoutMs: number;
  maxRetries: number;
  batchSize: number;
  fetch?: typeof fetch;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function validateVectors(payload: unknown, expectedCount: number) {
  const rawVectors = isRecord(payload) ? payload.vectors : undefined;
  if (!Array.isArray(rawVectors) || rawVectors.length !== expectedCount) {
    throw new Error("The embedding provider returned an incomplete batch.");
  }

  const vectors = rawVectors.map((rawVector) => {
    if (
      !Array.isArray(rawVector) ||
      rawVector.length === 0 ||
      rawVector.some((value) => typeof value !== "number" || !Number.isFinite(value))
    ) {
      throw new Error("The embedding provider returned invalid vectors.");
    }
    return rawVector as number[];
  });
  const dimensions = vectors[0]?.length;
  if (!dimensions || vectors.some((vector) => vector.length !== dimensions)) {
    throw new Error("The embedding provider returned invalid vectors.");
  }
  return vectors;
}

function abortError(signal: AbortSignal) {
  return signal.reason instanceof Error
    ? signal.reason
    : new DOMException("The embedding request was aborted.", "AbortError");
}

export class ModelServingEmbeddingClient implements EmbeddingClient {
  private readonly endpoint: string;
  private readonly apiKey: string | undefined;
  private readonly model: string;
  private readonly timeoutMs: number;
  private readonly maxRetries: number;
  private readonly batchSize: number;
  private readonly fetch: typeof fetch;

  constructor(options: ModelServingEmbeddingClientOptions) {
    this.endpoint = options.endpoint.replace(/\/+$/, "");
    this.apiKey = options.apiKey;
    this.model = options.model;
    this.timeoutMs = options.timeoutMs;
    this.maxRetries = options.maxRetries;
    this.batchSize = options.batchSize;
    this.fetch = options.fetch || globalThis.fetch;
  }

  async embed(
    texts: readonly string[],
    signal?: AbortSignal
  ): Promise<number[][]> {
    if (texts.length === 0) {
      return [];
    }

    const vectors: number[][] = [];
    for (let offset = 0; offset < texts.length; offset += this.batchSize) {
      const batch = texts.slice(offset, offset + this.batchSize);
      vectors.push(...(await this.embedBatch(batch, signal)));
    }
    const dimensions = vectors[0]?.length;
    if (
      vectors.length !== texts.length ||
      !dimensions ||
      vectors.some((vector) => vector.length !== dimensions)
    ) {
      throw new Error("The embedding provider returned invalid vectors.");
    }
    return vectors;
  }

  private async embedBatch(
    texts: readonly string[],
    signal?: AbortSignal
  ): Promise<number[][]> {
    let lastError: unknown;
    for (let attempt = 0; attempt <= this.maxRetries; attempt += 1) {
      if (signal?.aborted) {
        throw abortError(signal);
      }

      const controller = new AbortController();
      const abort = () => controller.abort(signal ? abortError(signal) : undefined);
      signal?.addEventListener("abort", abort, { once: true });
      const timeout = setTimeout(
        () => controller.abort(new Error("The embedding request timed out.")),
        this.timeoutMs
      );
      try {
        const response = await this.fetch(
          `${this.endpoint}/v1/embeddings/${encodeURIComponent(this.model)}`,
          {
            method: "POST",
            headers: {
              "content-type": "application/json",
              ...(this.apiKey
                ? { authorization: `Bearer ${this.apiKey}` }
                : {}),
            },
            body: JSON.stringify({ texts: [...texts] }),
            signal: controller.signal,
          }
        );
        if (!response.ok) {
          throw new Error(
            `The embedding provider returned HTTP ${response.status}.`
          );
        }
        return validateVectors(await response.json(), texts.length);
      } catch (error) {
        if (signal?.aborted) {
          throw abortError(signal);
        }
        lastError = error;
      } finally {
        clearTimeout(timeout);
        signal?.removeEventListener("abort", abort);
      }

      if (attempt < this.maxRetries) {
        await delay(250 * 2 ** attempt, undefined, signal ? { signal } : {});
      }
    }
    throw new Error("The embedding provider request failed.", {
      cause: lastError,
    });
  }
}
