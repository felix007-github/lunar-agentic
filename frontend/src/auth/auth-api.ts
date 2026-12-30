import { API_BASE_URL } from "@/services/api-config";
import { authenticatedFetch } from "@/services/authenticated-fetch.mjs";
import { notifyRiskReminders } from "@/services/risk-reminders";
import type { AccountCredentials, AuthUser, DocumentPermission, RegistrationStatus, UserRole } from "./types";

const root = API_BASE_URL + "/auth";

export class AuthRequestError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "AuthRequestError";
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}, protectedRequest = false): Promise<T> {
  let response: Response;
  try {
    response = await (protectedRequest ? authenticatedFetch : fetch)(root + path, {
      ...init,
      credentials: "include",
      cache: "no-store",
    });
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new AuthRequestError(0, "无法连接服务，请确认后端已启动后重试。");
  }
  if (response.status === 204) return undefined as T;
  const value = await response.json().catch(() => null);
  if (!response.ok) {
    throw new AuthRequestError(
      response.status,
      typeof value?.error === "string" ? value.error : `请求失败（HTTP ${response.status}），请重试。`,
    );
  }
  if (value === null) throw new AuthRequestError(response.status, "服务返回了无效响应，请重试。");
  return value as T;
}

const json = (body: unknown, method = "POST"): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const authApi = {
  status: (signal?: AbortSignal) => request<RegistrationStatus>("/status", { signal }),
  async me(signal?: AbortSignal): Promise<AuthUser | null> {
    try {
      return (await request<{ user: AuthUser }>("/me", { signal })).user;
    } catch (error) {
      if (error instanceof AuthRequestError && error.status === 401) return null;
      throw error;
    }
  },
  login: (credentials: AccountCredentials) => request<{ user: AuthUser }>("/login", json(credentials)),
  register: (credentials: AccountCredentials) => request<{ user: AuthUser }>("/register", json(credentials)),
  renew: (signal: AbortSignal) => request<{ user: AuthUser }>("/session/renew", { method: "POST", signal }),
  logout: () => request<void>("/logout", { method: "POST" }),
  users: (signal?: AbortSignal) => request<{ items: AuthUser[] }>("/users", { signal }, true),
  createUser: (credentials: AccountCredentials & { role: UserRole }) =>
    request<{ user: AuthUser }>("/users", json(credentials), true),
  async updateUser(id: string, changes: {
    active?: boolean;
    role?: UserRole;
    displayName?: string;
    documentPermission?: DocumentPermission;
    newPassword?: string;
  }, signal?: AbortSignal) {
    const result = await request<{ user: AuthUser }>(
      "/users/" + encodeURIComponent(id), { ...json(changes, "PATCH"), signal }, true,
    );
    if (changes.active !== undefined || changes.documentPermission !== undefined || changes.role !== undefined) {
      notifyRiskReminders("access");
    }
    return result;
  },
};
