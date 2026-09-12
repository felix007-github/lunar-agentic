import type {
  PageJumpTarget,
  ReviewPageImage,
} from "@/components/PdfPageStream/types";
import type { RevisionChangeJump } from "@lpcp/html-editor/core";
import {
  useCallback,
  useRef,
  useState,
  type Dispatch,
  type SetStateAction,
} from "react";

type UseReviewPageSyncOptions = {
  pages: ReviewPageImage[];
  activePage?: number;
  syncHtmlOnPdfScroll: boolean;
  setActivePage: Dispatch<SetStateAction<number | undefined>>;
};

type PageJumpOptions = {
  scrollHtml: boolean;
};

function getJumpToken() {
  return Date.now();
}

export function useReviewPageSync({
  pages,
  activePage,
  syncHtmlOnPdfScroll,
  setActivePage,
}: UseReviewPageSyncOptions) {
  const programmaticPdfPageRef = useRef<number | undefined>(undefined);
  const [jumpTarget, setJumpTarget] = useState<PageJumpTarget>();
  const [htmlScrollToken, setHtmlScrollToken] = useState<number>();

  const resetPageSync = useCallback(() => {
    programmaticPdfPageRef.current = undefined;
    setJumpTarget(undefined);
    setHtmlScrollToken(undefined);
  }, []);

  const jumpToPage = useCallback(
    (pageNumber: number, options: PageJumpOptions) => {
      const token = getJumpToken();
      programmaticPdfPageRef.current = pageNumber;
      setActivePage(pageNumber);
      setJumpTarget({
        pageNumber,
        token,
      });

      if (options.scrollHtml) {
        setHtmlScrollToken(token);
      }
    },
    [setActivePage],
  );

  const handleChangeJump = useCallback(
    (item: RevisionChangeJump) => {
      jumpToPage(item.page_number, { scrollHtml: true });
    },
    [jumpToPage],
  );

  const handleHtmlPageSectionClick = useCallback(
    (pageNumber: number) => {
      if (!pages.some((page) => page.page_number === pageNumber)) {
        return;
      }

      jumpToPage(pageNumber, { scrollHtml: false });
    },
    [jumpToPage, pages],
  );

  const handlePdfActivePageChange = useCallback(
    (pageNumber: number) => {
      const programmaticPdfPage = programmaticPdfPageRef.current;

      if (programmaticPdfPage !== undefined) {
        if (programmaticPdfPage === pageNumber) {
          programmaticPdfPageRef.current = undefined;
        }
        if (activePage !== pageNumber) {
          setActivePage(pageNumber);
        }
        return;
      }

      if (activePage === pageNumber) {
        return;
      }

      setActivePage(pageNumber);
      if (syncHtmlOnPdfScroll) {
        setHtmlScrollToken(getJumpToken());
      }
    },
    [activePage, setActivePage, syncHtmlOnPdfScroll],
  );

  const handlePdfPageJump = useCallback(
    (pageNumber: number) => {
      jumpToPage(pageNumber, { scrollHtml: true });
    },
    [jumpToPage],
  );

  return {
    jumpTarget,
    htmlScrollToken,
    resetPageSync,
    handleChangeJump,
    handleHtmlPageSectionClick,
    handlePdfActivePageChange,
    handlePdfPageJump,
  };
}
