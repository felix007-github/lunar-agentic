import serve from "@/services/http-client";
import { baseURL } from "@/services/documents-base";

export interface ReviewCase {
  review_case_id: string;
  pdf_file_id: string | null;
  html_file_id: string;
  html_version: string;
  pdf_filename?: string | null;
  html_filename?: string;
  display_name?: string | null;
  created_at: string;
  update_at: string;
}

export interface ReviewCaseListItem extends ReviewCase {
  pdf_filename: string | null;
  html_filename: string;
}

export interface ReviewCaseSnapshot extends ReviewCaseListItem {
  html: string;
}

export const getTaskDetail = (id: string, signal?: AbortSignal) => {
  return serve.get<ReviewCaseSnapshot>(`/review-cases/${id}`, { signal });
};

export const updateReviewCaseHtml = (id: string, html: string, expectedVersion: string, leaseId?: string) => {
  return serve.put<ReviewCaseSnapshot>(`/review-cases/${id}/html`, { html, expected_version: expectedVersion, lease_id: leaseId });
};

export const getFileDownloadUrl = (fileId: string) => {
  return `${baseURL}/files/${fileId}/download?t=${Date.now()}`;
};
