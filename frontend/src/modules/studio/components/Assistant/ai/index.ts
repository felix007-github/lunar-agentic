import {
  createConfiguredAiEditTransport,
  createConfiguredAiRetrievalTransport,
} from "./config";
import { STUDIO_CHAT_ENDPOINT, STUDIO_RETRIEVAL_ENDPOINT } from "../../../../../app/api-config";

export * from "./config";
export * from "./transport";
export * from "./retrieval";

export const aiEditTransport = createConfiguredAiEditTransport({
  endpoint: STUDIO_CHAT_ENDPOINT,
});

export const aiRetrievalTransport = createConfiguredAiRetrievalTransport({
  endpoint: STUDIO_RETRIEVAL_ENDPOINT,
});
