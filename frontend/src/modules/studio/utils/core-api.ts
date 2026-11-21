import { resolveApiBaseUrl } from "../../../app/api-config";

export function resolveCoreApiUrl(configured?: string, apiBase?: string): string {
  return resolveApiBaseUrl(configured?.trim() || apiBase);
}
