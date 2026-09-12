import type { AiServiceConfig } from "../config.js";
import { OpenAiCompatibleChatClient } from "../llm/openai-compatible-client.js";
import { GatewayAiProvider } from "./gateway-ai-provider.js";
import {
  type AiProvider,
  UnconfiguredAiProvider,
} from "./provider.js";

export function createConfiguredAiProvider(
  config: AiServiceConfig,
): AiProvider {
  if (config.providerMode === "gateway") {
    return new GatewayAiProvider(
      new OpenAiCompatibleChatClient(config.gateway),
    );
  }
  return new UnconfiguredAiProvider();
}
