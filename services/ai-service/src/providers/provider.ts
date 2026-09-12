import type { AiEditRequest } from "../protocol/lunar-ai-edit-v1.js";
import type {
  ConsolidationValidationProviderResult,
  ConsolidationValidationRequest,
} from "../protocol/consolidation-validation-v1.js";
import type {
  ConsolidationChatProviderResult,
  ConsolidationChatRequest,
} from "../protocol/consolidation-chat-v1.js";

export type AiProviderOptions = {
  signal: AbortSignal;
};

export interface AiProvider {
  readonly id: string;
  respond(request: AiEditRequest, options: AiProviderOptions): Promise<unknown>;
  validateConsolidation?(
    request: ConsolidationValidationRequest,
    options: AiProviderOptions,
  ): Promise<ConsolidationValidationProviderResult>;
  chatConsolidation?(
    request: ConsolidationChatRequest,
    options: AiProviderOptions,
  ): Promise<ConsolidationChatProviderResult>;
}

export class AiProviderUnavailableError extends Error {
  constructor(message = "No AI model provider is configured.") {
    super(message);
    this.name = "AiProviderUnavailableError";
  }
}

export class AiProviderOutputError extends Error {
  constructor(message = "The AI model returned an invalid result.") {
    super(message);
    this.name = "AiProviderOutputError";
  }
}

export class UnconfiguredAiProvider implements AiProvider {
  readonly id = "unconfigured";

  async respond(): Promise<never> {
    throw new AiProviderUnavailableError();
  }
}
