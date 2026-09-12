import cors from "@fastify/cors";
import Fastify, { type FastifyBaseLogger } from "fastify";
import { registerAiEditorRoute } from "./http/routes/ai-editor-route.js";
import { registerConsolidationRoutes } from "./http/routes/consolidation-routes.js";
import { registerHealthRoute } from "./http/routes/health-route.js";
import { registerRetrievalRoutes } from "./http/routes/retrieval-routes.js";
import type { AiProvider } from "./providers/provider.js";
import {
  type RetrievalService,
  UnconfiguredRetrievalService,
} from "./retrieval/types.js";

export type BuildAppOptions = {
  provider: AiProvider;
  retrieval?: RetrievalService;
  corsOrigins: readonly string[];
  logger?: boolean | FastifyBaseLogger;
};

export async function buildApp(options: BuildAppOptions) {
  const app = Fastify({
    logger: options.logger ?? false,
    bodyLimit: 64 * 1024 * 1024,
  });
  const retrieval = options.retrieval || new UnconfiguredRetrievalService();

  await app.register(cors, {
    origin: [...options.corsOrigins],
  });

  registerHealthRoute(app, options.provider, retrieval);
  registerRetrievalRoutes(app, {
    retrieval,
    corsOrigins: options.corsOrigins,
  });
  registerConsolidationRoutes(app, options.provider);
  registerAiEditorRoute(app, options.provider);

  return app;
}
