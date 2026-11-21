import { createAiConversationId } from "../../services/ai-editor/index";
import type { ChatMessage } from "./chat-history";
export function formatCharacterCount(value: number) {
  return value >= 1_000 ? `${(value / 1_000).toFixed(1)}K` : String(value);
}

export function formatElapsedTime(totalSeconds: number) {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const minutes = Math.floor(seconds / 60);
  return `${String(minutes).padStart(2, "0")}:${String(seconds % 60).padStart(
    2,
    "0"
  )}`;
}

export function formatLiteralPreview(value: string) {
  const normalized = value.replace(/\s+/g, " ").trim();
  return normalized.length > 60 ? `${normalized.slice(0, 60)}…` : normalized;
}

export function createMessage(
  role: ChatMessage["role"],
  text: string,
  tone?: ChatMessage["tone"],
  details?: Partial<Pick<ChatMessage, "status" | "metadata">>
): ChatMessage {
  return {
    id: createAiConversationId(),
    role,
    text,
    tone,
    status: tone === "error" ? "error" : "complete",
    ...details,
  };
}

export function getRejectedMessage(result: { code: string; message: string }) {
  return `${result.message}（${result.code}）`;
}
