import serve from "@/services/http-client";
import { baseURL } from "@/services/documents-base";

export interface ReviewCase {
  review_case_id: string;
  pdf_file_id: string | null;
  html_file_id: string;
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

export const getTaskDetail = (id: string) => {
  return serve.get<ReviewCaseListItem>(`/review-cases/${id}`);
};

export const updateReviewCaseHtml = (id: string, html: string) => {
  return serve.put<ReviewCaseListItem>(`/review-cases/${id}/html`, { html });
};

export const getFileDownloadUrl = (fileId: string) => {
  return `${baseURL}/files/${fileId}/download?t=${Date.now()}`;
};
