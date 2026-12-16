import { API_BASE_URL } from "./api-config";
import { authenticatedFetch } from "./authenticated-fetch.mjs";
import { baseURL } from "./documents-base";
import { requestSse } from "@/utils/sse";

export type DocumentEditorIdentity = Readonly<{ displayName: string }>;

type EditLeaseResponse = Readonly<{
  acquired: boolean;
  editor: DocumentEditorIdentity | null;
  version: string | null;
}>;

export class DocumentEditLeaseLost extends Error {
  constructor() {
    super("编辑权已失效，修改仍保留在当前页面。请确认编辑状态后再保存。");
  }
}

export class DocumentEditPermissionDenied extends Error {
  constructor() {
    super("您的账号暂无文档修改权限。");
  }
}

export function documentEditLeaseUrl(id: string, shared: boolean) {
  const identifier = encodeURIComponent(id);
  return shared
    ? `${API_BASE_URL}/library/items/${identifier}/edit-lease`
    : `${baseURL}/html-documents/${identifier}/edit-lease`;
}

export async function checkDocumentEditLease(
  url: string, leaseId: string, acquire: boolean, signal: AbortSignal, renewOnly = false,
) {
  const response = await authenticatedFetch(renewOnly ? `${url}?renew_only=true` : url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lease_id: leaseId, acquire }),
    signal,
  });
  if (response.status === 403) throw new DocumentEditPermissionDenied();
  if (!response.ok) throw new Error("暂时无法确认编辑状态。");
  return await response.json() as EditLeaseResponse;
}

export async function holdDocumentEditLease(url: string, leaseId: string, signal: AbortSignal) {
  const { response, events } = await requestSse(`${url}/hold`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lease_id: leaseId }),
    signal,
  });
  if (events) return events;
  await response.body?.cancel();
  if (response.status === 404 || response.status === 405) return;
  throw new Error("暂时无法连接编辑锁续期服务。");
}

export function watchDocumentEditLease(url: string, handlers: {
  onReady: (tracksExpiry: boolean) => void;
  onChange: () => void;
  onError: () => void;
}) {
  if (typeof EventSource === "undefined") return;
  const events = new EventSource(`${url}/events`, { withCredentials: true });
  events.addEventListener("ready", (event) => {
    let tracksExpiry = false;
    try {
      tracksExpiry = JSON.parse((event as MessageEvent<string>).data)?.tracksExpiry === true;
    } catch {
      // Older streams can still notify us about changes. Keep the polling fallback.
    }
    handlers.onReady(tracksExpiry);
  });
  events.addEventListener("change", handlers.onChange);
  events.addEventListener("error", handlers.onError);
  return events;
}

export async function releaseDocumentEditLease(url: string, leaseId: string) {
  const response = await authenticatedFetch(`${url}/release`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ lease_id: leaseId }),
    keepalive: true,
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) throw new Error("暂时无法释放编辑锁。");
}
