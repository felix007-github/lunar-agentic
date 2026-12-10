import { authenticatedFetch } from "@/services/authenticated-fetch.mjs";
import type { AiEditNodeReference } from "../../editor/index";
import { readChatRunId } from "./chat-run";
import { appendChatElapsed } from "../../utils/chat-elapsed";

export type ChatMessageStatus = "complete" | "error" | "stopped" | "pending" | "accepted" | "rejected" | "obsolete";
export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
  status: ChatMessageStatus;
  tone?: "error" | "success";
  sequence?: number;
  metadata?: { turnId?: string; runId?: string; proposalId?: string; nodeReferences?: AiEditNodeReference[] };
};
export type ChatOutcome =
  | { outcome: "accepted"; proposalId: string; nodeReferences?: AiEditNodeReference[] }
  | { outcome: "rejected"; proposalId: string }
  | { outcome: "obsolete"; proposalId: string; reason?: string }
  | { outcome: "stopped" }
  | { outcome: "error"; message?: string };
export type ChatHistoryPage = { messages: ChatMessage[]; hasMore: boolean };
export type ChatHistoryStore = {
  load(documentId: string, options?: { before?: number; signal?: AbortSignal }): Promise<ChatHistoryPage>;
  begin(documentId: string, turnId: string, instruction: string): Promise<ChatMessage[]>;
  report(documentId: string, turnId: string, outcome: ChatOutcome): Promise<ChatMessage[]>;
};

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isNodeReference(value: unknown): value is AiEditNodeReference {
  if (!record(value)) return false;
  const hash = (item: unknown) => typeof item === "string" && /^[a-f0-9]{16}$/.test(item);
  return value.version === 1 && typeof value.nodeType === "string" && value.nodeType.length > 0 && value.nodeType.length <= 80 &&
    typeof value.label === "string" && value.label.length > 0 && value.label.length <= 96 &&
    Array.isArray(value.path) && value.path.length > 0 && value.path.length <= 64 &&
    value.path.every(item => Number.isSafeInteger(item) && item >= 0 && item <= 1_000_000) &&
    hash(value.textHash) && hash(value.documentHash) && Number.isSafeInteger(value.occurrenceCount) &&
    Number(value.occurrenceCount) >= 1 && Number(value.occurrenceCount) <= 1_000_000 &&
    (value.beforeHash === "" || hash(value.beforeHash)) && (value.afterHash === "" || hash(value.afterHash));
}

export function readChatMessage(value: unknown, documentId: string): ChatMessage {
  if (!record(value) || value.review_case_id !== documentId || typeof value.id !== "string" ||
      (value.role !== "user" && value.role !== "assistant") || typeof value.content !== "string" ||
      !Number.isSafeInteger(value.sequence) || Number(value.sequence) < 1 ||
      !["complete", "error", "stopped", "pending", "accepted", "rejected", "obsolete"].includes(String(value.status))) {
    throw new Error("聊天记录格式无效，请重新加载。");
  }
  const metadata = record(value.metadata_json) ? value.metadata_json : {};
  return {
    id: value.id, role: value.role, text: value.content,
    status: value.status as ChatMessageStatus, sequence: Number(value.sequence),
    ...(metadata.tone === "error" || metadata.tone === "success" ? { tone: metadata.tone } : {}),
    metadata: {
      ...(typeof metadata.turnId === "string" ? { turnId: metadata.turnId } : {}),
      ...(readChatRunId(metadata.runId) ? { runId: readChatRunId(metadata.runId) } : {}),
      ...(typeof metadata.proposalId === "string" ? { proposalId: metadata.proposalId } : {}),
      ...(Array.isArray(metadata.nodeReferences) ? {
        nodeReferences: metadata.nodeReferences.filter(isNodeReference).slice(0, 100),
      } : {}),
    },
  };
}

// All chat traffic shares the configured AI endpoint. The browser never writes
// assistant content or model history to a persistence endpoint.
export function createHttpChatHistoryStore(aiChatEndpoint: string): ChatHistoryStore {
  const root = aiChatEndpoint.trim().replace(/\/chat\/?$/, "");
  if (!root) throw new Error("VITE_AI_EDITOR_ENDPOINT is required.");
  const endpoint = (id: string) => `${root}/documents/${encodeURIComponent(id)}`;
  async function request(documentId: string, url: string, init?: RequestInit) {
    const response = await authenticatedFetch(url, { ...init, signal: init?.signal ?? AbortSignal.timeout(15_000) });
    const data: unknown = await response.json();
    if (!response.ok) {
      const detail = record(data) && record(data.error) ? data.error.message : undefined;
      throw new Error(typeof detail === "string" ? detail : `聊天记录服务请求失败（${response.status}）。`);
    }
    if (!record(data) || !Array.isArray(data.items)) throw new Error("聊天记录格式无效，请重新加载。");
    const messages = data.items.map((item) => {
      const message = readChatMessage(item, documentId);
      return message.role === "assistant"
        ? { ...message, text: appendChatElapsed(message.text, message.metadata?.turnId) }
        : message;
    });
    return { messages, hasMore: data.has_more === true,
      runId: readChatRunId(data.runId) };
  }
  function withRun(messages: ChatMessage[], runId: string | undefined, turnId: string) {
    return messages.map((message) => runId && (!message.metadata?.turnId || message.metadata.turnId === turnId)
      ? { ...message, metadata: { ...message.metadata, turnId, runId } } : message);
  }
  return {
    async load(documentId, options = {}) {
      const query = options.before === undefined ? "" : `?before=${options.before}`;
      return request(documentId, `${endpoint(documentId)}/messages${query}`, { signal: options.signal });
    },
    async begin(documentId, turnId, instruction) {
      const page = await request(documentId, `${endpoint(documentId)}/turns/${encodeURIComponent(turnId)}`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ instruction }),
      });
      return withRun(page.messages, page.runId, turnId);
    },
    async report(documentId, turnId, outcome) {
      const page = await request(documentId, `${endpoint(documentId)}/turns/${encodeURIComponent(turnId)}/outcome`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(outcome),
        keepalive: true,
      });
      return withRun(page.messages, page.runId, turnId);
    },
  };
}
