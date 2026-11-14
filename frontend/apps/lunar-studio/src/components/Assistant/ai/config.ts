import { createHttpAiEditTransport } from "./transport";
import { createHttpAiRetrievalTransport } from "./retrieval";

export type AiEditTransportEnvironment = {
  endpoint?: string;
};

export type AiRetrievalTransportEnvironment = {
  endpoint?: string;
};

export function createConfiguredAiEditTransport(
  environment: AiEditTransportEnvironment,
) {
  const endpoint = environment.endpoint?.trim();
  if (!endpoint) {
    throw new Error("VITE_AI_EDITOR_ENDPOINT is required.");
  }
  return createHttpAiEditTransport(endpoint);
}

export function createConfiguredAiRetrievalTransport(
  environment: AiRetrievalTransportEnvironment,
) {
  const endpoint = environment.endpoint?.trim();
  if (!endpoint) {
    throw new Error("VITE_AI_RETRIEVAL_ENDPOINT is required.");
  }
  return createHttpAiRetrievalTransport(endpoint);
}
