import {
  createConfiguredAiEditTransport,
  createConfiguredAiRetrievalTransport,
} from "./config";

export * from "./config";
export * from "./transport";
export * from "./retrieval";

export const aiEditTransport = createConfiguredAiEditTransport({
  endpoint: import.meta.env.VITE_AI_EDITOR_ENDPOINT,
});

export const aiRetrievalTransport = createConfiguredAiRetrievalTransport({
  endpoint: import.meta.env.VITE_AI_RETRIEVAL_ENDPOINT,
});
