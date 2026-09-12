import { buildApp } from "./app.js";
import { readConfig } from "./config.js";
import { createConfiguredAiProvider } from "./providers/configured-provider.js";
import { createConfiguredRetrievalService } from "./retrieval/configured-retrieval.js";

const config = readConfig();
const app = await buildApp({
  corsOrigins: config.corsOrigins,
  logger: true,
  provider: createConfiguredAiProvider(config),
  retrieval: createConfiguredRetrievalService(config),
});

async function shutdown(signal: string) {
  app.log.info({ signal }, "Stopping AI service");
  await app.close();
  process.exit(0);
}

process.once("SIGINT", () => void shutdown("SIGINT"));
process.once("SIGTERM", () => void shutdown("SIGTERM"));

try {
  await app.listen({ host: config.host, port: config.port });
} catch (error) {
  app.log.error(error);
  process.exit(1);
}
