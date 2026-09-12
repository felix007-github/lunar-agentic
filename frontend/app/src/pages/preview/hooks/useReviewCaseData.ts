import { getFileDownloadUrl, getTaskDetail } from "@/api/task";
import { getReviewPdfPageCount } from "@/components/PdfPageStream/pdfCanvas";
import type { ReviewPageImage } from "@/components/PdfPageStream/types";
import { findChangedPagesInHtml } from "@lpcp/html-editor/core";
import {
  type Dispatch,
  type SetStateAction,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";

export type ReviewFileOption = {
  id: string;
  label: string;
  html: string;
  pdfUrl: string;
  htmlFileId: string;
  htmlFilename?: string;
};

type ReviewCaseState = Readonly<{
  reviewCaseId: string;
  selectedReviewFile: ReviewFileOption | undefined;
  pages: ReviewPageImage[];
  activePage: number | undefined;
  loadError: string | undefined;
}>;

const emptyReviewPages: ReviewPageImage[] = [];

async function fetchTextFile(url: string) {
  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(
      `Failed to download file: ${response.status} ${response.statusText}`,
    );
  }
  return response.text();
}

function buildReviewPages(pageCount: number, html: string): ReviewPageImage[] {
  const issuePages = new Set(
    findChangedPagesInHtml(html).map(
      (item) => item.page_number,
    ),
  );

  return Array.from({ length: pageCount }, (_, index) => {
    const pageNumber = index + 1;
    return {
      page_number: pageNumber,
      page_role: issuePages.has(pageNumber) ? "issue" : "context",
      chunk_id: `page_${String(pageNumber).padStart(3, "0")}`,
      image_url: "",
      has_issue: issuePages.has(pageNumber),
    };
  });
}

export function useReviewCaseData(reviewCaseId?: string) {
  const [state, setState] = useState<ReviewCaseState>();
  const isCurrentCase = Boolean(
    reviewCaseId && state?.reviewCaseId === reviewCaseId,
  );
  const selectedReviewFile = isCurrentCase
    ? state?.selectedReviewFile
    : undefined;
  const pages = isCurrentCase ? (state?.pages ?? emptyReviewPages) : emptyReviewPages;
  const activePage = isCurrentCase ? state?.activePage : undefined;
  const loading = Boolean(reviewCaseId) && !isCurrentCase;
  const loadError = !reviewCaseId
    ? "Missing review case id."
    : isCurrentCase
      ? state?.loadError
      : undefined;

  const activePageData = useMemo(
    () => pages.find((page) => page.page_number === activePage),
    [activePage, pages],
  );

  useEffect(() => {
    if (!reviewCaseId) {
      return undefined;
    }

    const caseId = reviewCaseId;
    let cancelled = false;

    async function loadReviewCase() {
      const reviewCaseRes = await getTaskDetail(caseId);
      if (!reviewCaseRes.success || !reviewCaseRes.data) {
        throw new Error(reviewCaseRes.message || "Failed to load review case.");
      }

      const reviewCase = reviewCaseRes.data;
      const pdfUrl = getFileDownloadUrl(reviewCase.pdf_file_id);
      const htmlUrl = getFileDownloadUrl(reviewCase.html_file_id);
      const [rawHtml, pageCount] = await Promise.all([
        fetchTextFile(htmlUrl),
        getReviewPdfPageCount(pdfUrl),
      ]);
      const nextPages = buildReviewPages(pageCount, rawHtml);

      if (cancelled) {
        return;
      }

      setState({
        reviewCaseId: caseId,
        selectedReviewFile: {
          id: reviewCase.review_case_id,
          label: reviewCase.pdf_filename,
          html: rawHtml,
          pdfUrl,
          htmlFileId: reviewCase.html_file_id,
          htmlFilename: reviewCase.html_filename,
        },
        pages: nextPages,
        activePage: nextPages[0]?.page_number,
        loadError: undefined,
      });
    }

    loadReviewCase()
      .catch((error: Error) => {
        if (cancelled) {
          return;
        }
        setState({
          reviewCaseId: caseId,
          selectedReviewFile: undefined,
          pages: [],
          activePage: undefined,
          loadError: error.message || "Failed to load review case resources.",
        });
      });

    return () => {
      cancelled = true;
    };
  }, [reviewCaseId]);

  const setSelectedReviewFile = useCallback<
    Dispatch<SetStateAction<ReviewFileOption | undefined>>
  >(
    (nextValue) => {
      setState((current) => {
        if (!reviewCaseId || current?.reviewCaseId !== reviewCaseId) {
          return current;
        }
        const nextSelectedReviewFile = typeof nextValue === "function"
          ? nextValue(current.selectedReviewFile)
          : nextValue;
        return { ...current, selectedReviewFile: nextSelectedReviewFile };
      });
    },
    [reviewCaseId],
  );

  const setActivePage = useCallback<
    Dispatch<SetStateAction<number | undefined>>
  >(
    (nextValue) => {
      setState((current) => {
        if (!reviewCaseId || current?.reviewCaseId !== reviewCaseId) {
          return current;
        }
        const nextActivePage = typeof nextValue === "function"
          ? nextValue(current.activePage)
          : nextValue;
        return { ...current, activePage: nextActivePage };
      });
    },
    [reviewCaseId],
  );

  return {
    selectedReviewFile,
    setSelectedReviewFile,
    pages,
    activePage,
    setActivePage,
    activePageData,
    loading,
    loadError,
  };
}
