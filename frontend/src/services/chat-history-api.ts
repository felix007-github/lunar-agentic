import { createHttpChatHistoryStore } from "@/models/assistant/chat-history";
import { STUDIO_CHAT_ENDPOINT } from "./api-config";

export const htmlDocumentChatHistory = createHttpChatHistoryStore(STUDIO_CHAT_ENDPOINT);
