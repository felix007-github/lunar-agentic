import { createHttpChatHistoryStore } from "@/components/Assistant/chat/chat-history";

export const reviewCaseChatHistory = createHttpChatHistoryStore(import.meta.env.VITE_AI_EDITOR_ENDPOINT);
