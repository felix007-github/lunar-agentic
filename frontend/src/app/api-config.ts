export function resolveApiBaseUrl(configured?: string): string {
  return configured?.trim().replace(/\/+$/, "") || "/api";
}

export function resolveApiEndpoint(base: string, path: string, override?: string): string {
  return override?.trim() || `${resolveApiBaseUrl(base)}/${path.replace(/^\/+/, "")}`;
}

export const API_BASE_URL = resolveApiBaseUrl(import.meta.env.VITE_API_URL);
export const CORE_API_URL = import.meta.env.VITE_CORE_API_URL?.trim() || API_BASE_URL;
export const STUDIO_CHAT_ENDPOINT = resolveApiEndpoint(API_BASE_URL, "ai-editor/chat", import.meta.env.VITE_AI_EDITOR_ENDPOINT);
export const STUDIO_RETRIEVAL_ENDPOINT = resolveApiEndpoint(API_BASE_URL, "ai-editor/retrieval", import.meta.env.VITE_AI_RETRIEVAL_ENDPOINT);
