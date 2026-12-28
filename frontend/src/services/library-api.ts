import serve from "./http-client";
import { API_BASE_URL } from "./api-config";
import { authenticatedFetch, sessionRequestSignal } from "./authenticated-fetch.mjs";
import type { LibraryDocumentType, LibraryImport, LibraryIndexStatuses, LibraryItem, LibraryItemContent, LibraryList, LibraryQuery, LibraryUpload } from "@/types/library";

const itemPath = (id: string) => "/library/items/" + encodeURIComponent(id);
const downloadUrl = (id: string) => API_BASE_URL + itemPath(id) + "/download";

export const libraryApi = {
  list: (params: LibraryQuery, signal?: AbortSignal) => serve.get<LibraryList>("/library", {
    baseURL: API_BASE_URL, params, paramsSerializer: { indexes: null }, signal,
  }),
  indexStatuses: (itemIds: string[], signal?: AbortSignal) => serve.post<{ statuses: LibraryIndexStatuses }>(
    "/library/index-status", { itemIds }, { baseURL: API_BASE_URL, signal },
  ),
  retryIndex: (id: string, signal?: AbortSignal) => serve.post<{ status: "queued" }>(
    itemPath(id) + "/index-retry", {}, { baseURL: API_BASE_URL, signal },
  ),
  item: (id: string, signal?: AbortSignal) => serve.get<LibraryItemContent>(itemPath(id), { baseURL: API_BASE_URL, signal }),
  saveHtml: (id: string, html: string, expectedVersion: string, signal?: AbortSignal, leaseId?: string) => serve.put<LibraryItemContent>(
    itemPath(id) + "/html", { html, expected_version: expectedVersion, lease_id: leaseId }, { baseURL: API_BASE_URL, signal },
  ),
  rename: (id: string, title: string, signal?: AbortSignal) => serve.request<{ item: LibraryItem }>({
    method: "PATCH", url: itemPath(id), baseURL: API_BASE_URL, data: { title }, signal,
  }),
  downloadUrl,
  pdfPreviewUrl: (id: string, page?: number) => downloadUrl(id) + "?inline=true" + (page === undefined ? "" : `#page=${page}`),
  upload: (files: File[], documentType: LibraryDocumentType, signal?: AbortSignal) => {
    const body = new FormData();
    body.append("document_type", documentType);
    files.forEach(file => body.append("files", file));
    return serve.post<LibraryUpload>("/library/files", body, { baseURL: API_BASE_URL, signal, headers: { "Content-Type": "multipart/form-data" } });
  },
  import: (signal?: AbortSignal) => serve.post<LibraryImport>("/library/import", {}, { baseURL: API_BASE_URL, signal }),
  delete: (id: string, signal?: AbortSignal) => serve.delete<void>(itemPath(id), { baseURL: API_BASE_URL, signal }),
};

export async function downloadLibraryItem(item: Pick<LibraryItem, "id" | "filename">) {
  const signal = sessionRequestSignal();
  try {
    const response = await authenticatedFetch(libraryApi.downloadUrl(item.id), { signal });
    if (signal.aborted) return;
    if (!response.ok) throw new Error(`下载失败（HTTP ${response.status}），请重试。`);
    const blob = await response.blob();
    if (signal.aborted) return;
    const encodedFilename = /filename\*=UTF-8''([^;]+)/i.exec(response.headers.get("Content-Disposition") ?? "")?.[1];
    let filename = item.filename;
    if (encodedFilename) {
      try { filename = decodeURIComponent(encodedFilename); } catch { /* Keep the listed filename. */ }
    }
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.hidden = true;
    document.body.append(link);
    try { link.click(); } finally {
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  } catch (error) {
    if (!signal.aborted) throw error;
  }
}
