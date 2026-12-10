import { API_BASE_URL, resolveApiEndpoint } from './api-config';
import { authenticatedFetch } from './authenticated-fetch.mjs';

export const LEGAL_API = resolveApiEndpoint(API_BASE_URL, 'legal', import.meta.env.VITE_LEGAL_API_URL);

export async function request<T>(base: string, path: string, body?: unknown, signal?: AbortSignal, method?: 'PATCH' | 'DELETE'): Promise<T> {
  let response: Response;
  try {
    response = await authenticatedFetch(base + path, {
      signal,
      ...(body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
      ...(method ? { method } : {}),
    });
  } catch (error) {
    if (signal?.aborted) throw error;
    throw new Error('无法连接服务，请确认对应后端已启动。');
  }
  let value;
  try { value = await response.json(); }
  catch { throw new Error(`服务返回无效响应（HTTP ${response.status}），请确认对应后端已启动。`); }
  if (!response.ok) throw new Error(value.error || `请求失败（HTTP ${response.status}）`);
  return value as T;
}

export const errorText = (error: unknown) => error instanceof Error ? error.message : String(error);
