import { resolveApiBaseUrl } from "./api-config";

export function resolveCoreApiUrl(configured?: string, apiBase?: string): string {
  return resolveApiBaseUrl(configured?.trim() || apiBase);
}

export const baseURL = resolveCoreApiUrl(import.meta.env.VITE_CORE_API_URL, import.meta.env.VITE_API_URL);
