import { API_BASE_URL, resolveApiEndpoint } from "./api-config";
import { authenticatedFetch } from "./authenticated-fetch.mjs";
import type { CitationDocument, CitationDocumentSummary } from "../types/citations";
import type { Conversation } from "../types/search";

const root = resolveApiEndpoint(API_BASE_URL, "citations/documents");
const documentUrl = (id: string) => root + "/" + encodeURIComponent(id);

async function request<T>(
  url: string,
  signal?: AbortSignal,
  init?: RequestInit
): Promise<T> {
  const response = await authenticatedFetch(url, { ...init, signal });
  const value = await response.json();
  if (!response.ok) {
    const message =
      typeof value.error === "string" ? value.error : value.error?.message;
    throw new Error(
      message || `请求失败（HTTP ${response.status}），请稍后重试。`
    );
  }
  return value as T;
}

const jsonBody = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const citationsApi = {
  get: (id: string, signal?: AbortSignal) =>
    request<CitationDocument>(documentUrl(id), signal),
  summary: (id: string, signal?: AbortSignal) =>
    request<CitationDocumentSummary>(documentUrl(id) + "?include_preview=false", signal),
  upload: (
    file: File,
    conversationId: string,
    signal?: AbortSignal
  ) => {
    const form = new FormData();
    form.append("file", file);
    form.append("conversationId", conversationId);
    return request<CitationDocumentSummary & { id: string }>(root + "?include_preview=false", signal, {
      method: "POST",
      body: form,
    });
  },
  conversation: (id: string, signal?: AbortSignal) =>
    request<Conversation>(
      documentUrl(id) + "/conversation",
      signal,
      jsonBody({})
    ),
  exportUrl: (id: string) => documentUrl(id) + "/export",
};
