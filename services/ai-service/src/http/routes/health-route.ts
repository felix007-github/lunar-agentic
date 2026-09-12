import type { FastifyInstance } from "fastify";
import type { AiProvider } from "../../providers/provider.js";
import type { RetrievalService } from "../../retrieval/types.js";

export function registerHealthRoute(
  app: FastifyInstance,
  provider: AiProvider,
  retrieval: RetrievalService,
) {
  app.get("/health", async () => ({
    status: "ok",
    service: "wukong-redline-ai",
    protocolVersion: "lunar-ai-edit/v1",
    provider: provider.id,
    retrieval: retrieval.id,
  }));
}
