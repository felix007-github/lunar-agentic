import serve from "@/services/http-client";
import { baseURL } from "@/services/documents-base";
export interface FileRecord {
  file_id: string;
  filename: string;
  content_type: string;
  size: number;
  deduplicated: boolean;
}

export interface SkippedFile {
  filename: string;
  reason: string;
}

export interface UploadResult {
  files: FileRecord[];
  skipped: SkippedFile[];
}

export interface ReviewCase {
  review_case_id: string;
  pdf_file_id: string;
  html_file_id: string;
  pdf_filename?: string;
  html_filename?: string;
  created_at: string;
  update_at: string;
}

export interface ReviewCaseListItem extends ReviewCase {
  pdf_filename: string;
  html_filename: string;
}

export interface ReviewCaseList {
  items: ReviewCaseListItem[];
  total: number;
}

export const getTaskList = (params: { page: number; size: number }) => {
  return serve.get<ReviewCaseList>("/review-cases", { params });
};

export const uploadFiles = (files: File[]) => {
  const formData = new FormData();
  files.forEach((file) => {
    formData.append("files", file);
  });

  return serve.post<UploadResult>("/files", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
  });
};

export const createReviewCase = (pdfFileId: string, htmlFileId: string) => {
  return serve.post<ReviewCase>("/review-cases", {
    pdf_file_id: pdfFileId,
    html_file_id: htmlFileId,
  });
};

export const getTaskDetail = (id: string) => {
  return serve.get<ReviewCaseListItem>(`/review-cases/${id}`);
};

export const updateReviewCaseHtml = (id: string, html: string) => {
  return serve.put<ReviewCaseListItem>(`/review-cases/${id}/html`, { html });
};

export const deleteReviewCase = (id: string) => {
  return serve.delete<void>(`/review-cases/${id}`);
};

export const getFileDownloadUrl = (fileId: string) => {
  return `${baseURL}/files/${fileId}/download?t=${Date.now()}`;
};
