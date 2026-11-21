import { createHttpChatHistoryStore } from "@studio/components/Assistant/chat/chat-history";
import { STUDIO_CHAT_ENDPOINT } from "../../../app/api-config";

export const reviewCaseChatHistory = createHttpChatHistoryStore(STUDIO_CHAT_ENDPOINT);
