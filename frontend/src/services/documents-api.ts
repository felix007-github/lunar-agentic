import serve from "@/services/http-client";

interface HtmlDocumentSnapshot {
  html_version: string;
  html_filename: string;
  display_name?: string | null;
  html: string;
}

const htmlDocumentPath = (id: string) => `/html-documents/${encodeURIComponent(id)}`;

export const getHtmlDocument = (id: string, signal?: AbortSignal) => {
  return serve.get<HtmlDocumentSnapshot>(htmlDocumentPath(id), { signal });
};

export const saveHtmlDocument = (id: string, html: string, expectedVersion: string, leaseId?: string) => {
  return serve.put<HtmlDocumentSnapshot>(`${htmlDocumentPath(id)}/html`, { html, expected_version: expectedVersion, lease_id: leaseId });
};
