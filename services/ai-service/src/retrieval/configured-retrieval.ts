import type { AiServiceConfig } from "../config.js";
import { ModelServingEmbeddingClient } from "../llm/model-serving-embedding-client.js";
import { OpenAiCompatibleEmbeddingClient } from "../llm/openai-compatible-embedding-client.js";
import { HybridRetrievalService } from "./hybrid-retrieval-service.js";
import { QdrantVectorStore } from "./qdrant-vector-store.js";
import {
  type RetrievalService,
  UnconfiguredRetrievalService,
} from "./types.js";

export function createConfiguredRetrievalService(
  config: AiServiceConfig
): RetrievalService {
  if (config.retrievalMode !== "qdrant") {
    return new UnconfiguredRetrievalService();
  }
  const embeddingConfig = config.retrieval.embedding;
  const embeddings =
    embeddingConfig.provider === "model-serving"
      ? new ModelServingEmbeddingClient(embeddingConfig)
      : new OpenAiCompatibleEmbeddingClient(embeddingConfig);
  return new HybridRetrievalService(
    embeddings,
    new QdrantVectorStore({
      url: config.retrieval.qdrant.url,
      collection: config.retrieval.qdrant.collection,
      timeoutMs: config.retrieval.qdrant.timeoutMs,
      ...(config.retrieval.qdrant.apiKey
        ? { apiKey: config.retrieval.qdrant.apiKey }
        : {}),
    })
  );
}
