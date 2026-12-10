import { authenticatedFetch } from "@/services/authenticated-fetch.mjs";
import {
  getFileDownloadUrl,
  getTaskDetail,
  updateReviewCaseHtml,
} from "@/services/documents-api";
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

async function fetchHtmlFile(url: string) {
  const response = await authenticatedFetch(url);
  if (!response.ok) {
    throw new Error(
      `Failed to download HTML: ${response.status} ${response.statusText}`,
    );
  }
  return response.text();
}

export function useDocument(reviewCaseId?: string) {
  const [loadedDocument, setLoadedDocument] =
    useState<DocumentState>();

  const document: DocumentState =
    !reviewCaseId
      ? {
          documentId: "",
          initialHtml: "",
          error: "Missing review case id.",
          sourceHtml: "",
          status: "error",
          targetHtml: "",
          title: "Document Review",
        }
      : loadedDocument?.documentId === reviewCaseId
        ? loadedDocument
        : {
            documentId: reviewCaseId,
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
          pdfUrl: getFileDownloadUrl(reviewCase.pdf_file_id),
          sourceHtml: "",
          status: "ready",
          targetHtml,
          title: reviewCase.html_filename || "Document Review",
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
        if (!current || current.documentId !== reviewCaseId) {
          return current;
        }
        return { ...current, targetHtml };
      });
    },
    [reviewCaseId],
  );

  const saveTargetHtml = useCallback(
    async (targetHtml: string) => {
      if (!reviewCaseId) {
        throw new Error("Missing review case id.");
      }
      const response = await updateReviewCaseHtml(reviewCaseId, targetHtml);
      if (!response.success || !response.data) {
        throw new Error(response.message || "Failed to save HTML.");
      }
      updateTargetHtml(targetHtml);
    },
    [reviewCaseId, updateTargetHtml],
  );

  return {
    canSave: document.status === "ready",
    document,
    saveTargetHtml,
    updateTargetHtml,
  } as const;
}
