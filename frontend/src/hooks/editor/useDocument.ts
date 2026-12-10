import { authenticatedFetch } from "@/services/authenticated-fetch.mjs";
import {
  getFileDownloadUrl,
  getTaskDetail,
  updateReviewCaseHtml,
} from "@/services/documents-api";
import { libraryApi } from "@/services/library-api";
import type { LibraryItemContent } from "@/types/library";
import { useCallback, useEffect, useState } from "react";

type DocumentState = Readonly<{
  documentId: string;
  // Only loading another document replaces the editor input. Exported updates
  // are snapshots for validation/persistence and must not reset its undo stack.
  initialHtml: string;
  error?: string;
  pdfUrl?: string;
  sourceHtml: string;
  status: "error" | "loading" | "ready";
  targetHtml: string;
  title: string;
}>;

export type ReviewDocumentSource = Readonly<
  { reviewCaseId?: string; libraryReview?: never } |
  { reviewCaseId?: never; libraryReview: LibraryItemContent }
>;

async function fetchHtmlFile(url: string) {
  const response = await authenticatedFetch(url);
  if (!response.ok) {
    throw new Error(
      `Failed to download HTML: ${response.status} ${response.statusText}`,
    );
  }
  return response.text();
}

export function useDocument({ reviewCaseId, libraryReview }: ReviewDocumentSource) {
  const documentId = libraryReview?.item.id ?? reviewCaseId;
  const [loadedDocument, setLoadedDocument] = useState<DocumentState | undefined>(() => {
    if (!libraryReview) return undefined;
    const { item, content } = libraryReview;
    const pdf = item.files?.find(file => file.contentType === "application/pdf");
    return {
      documentId: item.id,
      initialHtml: content ?? "",
      pdfUrl: pdf ? libraryApi.pdfPreviewUrl(pdf.id) : undefined,
      sourceHtml: "",
      status: "ready",
      targetHtml: content ?? "",
      title: item.title || item.filename || "Document Review",
    };
  });

  const document: DocumentState =
    !documentId
      ? {
          documentId: "",
          initialHtml: "",
          error: "Missing review case id.",
          sourceHtml: "",
          status: "error",
          targetHtml: "",
          title: "Document Review",
        }
      : loadedDocument?.documentId === documentId
        ? loadedDocument
        : {
            documentId,
            initialHtml: "",
            sourceHtml: "",
            status: "loading",
            targetHtml: "",
            title: "Loading document…",
          };

  useEffect(() => {
    if (!reviewCaseId) {
      return;
    }

    const caseId = reviewCaseId;
    let cancelled = false;

    const loadDocument = async () => {
      const reviewCaseResponse = await getTaskDetail(caseId);
      if (!reviewCaseResponse.success || !reviewCaseResponse.data) {
        throw new Error(
          reviewCaseResponse.message || "Failed to load review case.",
        );
      }
      const reviewCase = reviewCaseResponse.data;
      const targetHtml = await fetchHtmlFile(
        getFileDownloadUrl(reviewCase.html_file_id),
      );
      if (!cancelled) {
        setLoadedDocument({
          documentId: caseId,
          initialHtml: targetHtml,
          pdfUrl: reviewCase.pdf_file_id ? getFileDownloadUrl(reviewCase.pdf_file_id) : undefined,
          sourceHtml: "",
          status: "ready",
          targetHtml,
          title: reviewCase.display_name || reviewCase.html_filename || "Document Review",
        });
      }
    };

    void loadDocument().catch((error: unknown) => {
      if (cancelled) {
        return;
      }
      setLoadedDocument({
        documentId: caseId,
        initialHtml: "",
        error:
          error instanceof Error ? error.message : "Failed to load HTML.",
        sourceHtml: "",
        status: "error",
        targetHtml: "",
        title: "Document Review",
      });
    });

    return () => {
      cancelled = true;
    };
  }, [reviewCaseId]);

  const updateTargetHtml = useCallback(
    (targetHtml: string) => {
      setLoadedDocument((current) => {
        if (!current || current.documentId !== documentId) {
          return current;
        }
        return { ...current, targetHtml };
      });
    },
    [documentId],
  );

  const saveTargetHtml = useCallback(
    async (targetHtml: string) => {
      const response = libraryReview
        ? await libraryApi.saveReviewHtml(libraryReview.item.id, targetHtml)
        : reviewCaseId ? await updateReviewCaseHtml(reviewCaseId, targetHtml) : undefined;
      if (!response?.success || !response.data) {
        throw new Error(response?.message || "Failed to save HTML.");
      }
      updateTargetHtml(targetHtml);
    },
    [libraryReview, reviewCaseId, updateTargetHtml],
  );

  return {
    canSave: document.status === "ready",
    document,
    saveTargetHtml,
    updateTargetHtml,
  } as const;
}
