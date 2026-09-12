import { z } from "zod";

const environmentSchema = z.object({
  NODE_ENV: z.enum(["development", "test", "production"]),
  HOST: z.string().trim().min(1),
  PORT: z.coerce.number().int().min(1).max(65_535),
  CORS_ORIGINS: z.string().trim().min(1),
  AI_PROVIDER: z.enum(["none", "gateway"]),
  AI_GATEWAY_ENDPOINT: z.string().trim().url().optional(),
  AI_GATEWAY_TENANT_KEY: z.string().trim().min(1).optional(),
  AI_MODEL: z.string().trim().min(1).optional(),
  AI_TIMEOUT_MS: z.coerce
    .number()
    .int()
    .min(1_000)
    .max(10 * 60_000)
    .optional(),
  AI_MAX_RETRIES: z.coerce.number().int().min(0).max(5).optional(),
  RETRIEVAL_PROVIDER: z.enum(["none", "qdrant"]).default("none"),
  AI_EMBEDDING_PROVIDER: z
    .enum(["openai-compatible", "model-serving"])
    .optional(),
  AI_EMBEDDING_ENDPOINT: z.string().trim().url().optional(),
  AI_EMBEDDING_API_KEY: z.string().trim().min(1).optional(),
  AI_EMBEDDING_MODEL: z.string().trim().min(1).optional(),
  AI_EMBEDDING_TIMEOUT_MS: z.coerce
    .number()
    .int()
    .min(1_000)
    .max(10 * 60_000)
    .optional(),
  AI_EMBEDDING_MAX_RETRIES: z.coerce.number().int().min(0).max(5).optional(),
  AI_EMBEDDING_BATCH_SIZE: z.coerce.number().int().min(1).max(2_048).optional(),
  QDRANT_URL: z.string().trim().url().optional(),
  QDRANT_API_KEY: z.string().trim().min(1).optional(),
  QDRANT_COLLECTION: z.string().trim().min(1).max(255).optional(),
  QDRANT_TIMEOUT_MS: z.coerce
    .number()
    .int()
    .min(1_000)
    .max(10 * 60_000)
    .optional(),
});

const aiGatewayConfigSchema = z
  .object({
    endpoint: z.url(),
    tenantKey: z.string().trim().min(1),
    model: z.string().trim().min(1),
    timeoutMs: z
      .number()
      .int()
      .min(1_000)
      .max(10 * 60_000),
    maxRetries: z.number().int().min(0).max(5),
  })
  .strict();

const embeddingBaseConfigSchema = z.object({
  endpoint: z.url(),
  model: z.string().trim().min(1),
  timeoutMs: z
    .number()
    .int()
    .min(1_000)
    .max(10 * 60_000),
  maxRetries: z.number().int().min(0).max(5),
  batchSize: z.number().int().min(1).max(2_048),
});

const embeddingConfigSchema = z.discriminatedUnion("provider", [
  embeddingBaseConfigSchema
    .extend({
      provider: z.literal("openai-compatible"),
      apiKey: z.string().trim().min(1),
    })
    .strict(),
  embeddingBaseConfigSchema
    .extend({
      provider: z.literal("model-serving"),
      apiKey: z.string().trim().min(1).optional(),
    })
    .strict(),
]);

const retrievalConfigSchema = z
  .object({
    embedding: embeddingConfigSchema,
    qdrant: z
      .object({
        url: z.url(),
        apiKey: z.string().trim().min(1).optional(),
        collection: z.string().trim().min(1).max(255),
        timeoutMs: z
          .number()
          .int()
          .min(1_000)
          .max(10 * 60_000),
      })
      .strict(),
  })
  .strict();

export type AiProviderMode = "none" | "gateway";

export type AiGatewayConfig = z.infer<typeof aiGatewayConfigSchema>;
export type RetrievalConfig = z.infer<typeof retrievalConfigSchema>;

type AiServiceBaseConfig = {
  nodeEnvironment: "development" | "test" | "production";
  host: string;
  port: number;
  corsOrigins: readonly string[];
};

type AiProviderConfig =
  | {
      providerMode: "gateway";
      gateway: AiGatewayConfig;
    }
  | {
      providerMode: Exclude<AiProviderMode, "gateway">;
      gateway?: never;
    };

type RetrievalProviderConfig =
  | { retrievalMode: "qdrant"; retrieval: RetrievalConfig }
  | { retrievalMode: "none"; retrieval?: never };

export type AiServiceConfig = AiServiceBaseConfig &
  AiProviderConfig &
  RetrievalProviderConfig;

export function readConfig(
  environment: NodeJS.ProcessEnv = process.env
): AiServiceConfig {
  const parsed = environmentSchema.parse(environment);
  const providerMode = parsed.AI_PROVIDER;
  const baseConfig: AiServiceBaseConfig = {
    nodeEnvironment: parsed.NODE_ENV,
    host: parsed.HOST,
    port: parsed.PORT,
    corsOrigins: parsed.CORS_ORIGINS.split(",")
      .map((origin) => origin.trim())
      .filter(Boolean),
  };
  const providerConfig: AiProviderConfig =
    providerMode === "gateway"
      ? {
          providerMode,
          gateway: aiGatewayConfigSchema.parse({
            endpoint: parsed.AI_GATEWAY_ENDPOINT,
            tenantKey: parsed.AI_GATEWAY_TENANT_KEY,
            model: parsed.AI_MODEL,
            timeoutMs: parsed.AI_TIMEOUT_MS,
            maxRetries: parsed.AI_MAX_RETRIES,
          }),
        }
      : { providerMode };
  const retrievalMode = parsed.RETRIEVAL_PROVIDER;
  const retrievalProviderConfig: RetrievalProviderConfig =
    retrievalMode === "qdrant"
      ? {
          retrievalMode,
          retrieval: retrievalConfigSchema.parse({
            embedding: {
              provider:
                parsed.AI_EMBEDDING_PROVIDER || "openai-compatible",
              endpoint: parsed.AI_EMBEDDING_ENDPOINT,
              ...(parsed.AI_EMBEDDING_API_KEY
                ? { apiKey: parsed.AI_EMBEDDING_API_KEY }
                : {}),
              model: parsed.AI_EMBEDDING_MODEL,
              timeoutMs: parsed.AI_EMBEDDING_TIMEOUT_MS,
              maxRetries: parsed.AI_EMBEDDING_MAX_RETRIES,
              batchSize: parsed.AI_EMBEDDING_BATCH_SIZE,
            },
            qdrant: {
              url: parsed.QDRANT_URL,
              apiKey: parsed.QDRANT_API_KEY,
              collection: parsed.QDRANT_COLLECTION,
              timeoutMs: parsed.QDRANT_TIMEOUT_MS,
            },
          }),
        }
      : { retrievalMode };
  return {
    ...baseConfig,
    ...providerConfig,
    ...retrievalProviderConfig,
  };
}
