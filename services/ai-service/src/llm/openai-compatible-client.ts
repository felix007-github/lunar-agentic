import OpenAI from "openai";
import type { AiGatewayConfig } from "../config.js";
import type {
  ChatModelClient,
  ChatModelRequest,
  ChatModelResponse,
} from "./chat-model-client.js";

export type OpenAiCompatibleChatClientOptions = AiGatewayConfig & {
  fetch?: typeof fetch;
};

export class AiGatewayRequestError extends Error {
  constructor(
    readonly status?: number,
    readonly requestId?: string,
  ) {
    super(
      status
        ? `AI Gateway request failed with HTTP ${status}.`
        : "AI Gateway request failed.",
    );
    this.name = "AiGatewayRequestError";
  }
}

function safeGatewayError(error: unknown) {
  if (!error || typeof error !== "object") {
    return new AiGatewayRequestError();
  }
  const value = error as { status?: unknown; request_id?: unknown };
  return new AiGatewayRequestError(
    typeof value.status === "number" ? value.status : undefined,
    typeof value.request_id === "string" ? value.request_id : undefined,
  );
}

export class OpenAiCompatibleChatClient implements ChatModelClient {
  private readonly client: OpenAI;
  private readonly model: string;

  constructor(options: OpenAiCompatibleChatClientOptions) {
    this.model = options.model;
    this.client = new OpenAI({
      apiKey: options.tenantKey,
      baseURL: options.endpoint.replace(/\/+$/, ""),
      timeout: options.timeoutMs,
      maxRetries: options.maxRetries,
      ...(options.fetch ? { fetch: options.fetch } : {}),
    });
  }

  async complete(request: ChatModelRequest): Promise<ChatModelResponse> {
    try {
      const completion = await this.client.chat.completions.create(
        {
          model: this.model,
          messages: request.messages.map((message) => ({
            role: message.role,
            content: message.content,
          })),
          stream: false,
        },
        { signal: request.signal },
      );
      return {
        content: completion.choices[0]?.message.content ?? "",
      };
    } catch (error) {
      if (request.signal.aborted) {
        throw error;
      }
      throw safeGatewayError(error);
    }
  }
}
