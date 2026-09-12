export type ChatModelMessage = {
  role: "system" | "user" | "assistant";
  content: string;
};

export type ChatModelRequest = {
  messages: readonly ChatModelMessage[];
  signal: AbortSignal;
};

export type ChatModelResponse = {
  content: string;
};

export interface ChatModelClient {
  complete(request: ChatModelRequest): Promise<ChatModelResponse>;
}
