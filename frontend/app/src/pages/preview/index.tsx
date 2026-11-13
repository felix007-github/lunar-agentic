import { useParams } from "react-router-dom";
import Loading from "@/components/Loading";
import PdfPageStream from "@/components/PdfPageStream";
import {
  type Dispatch,
  type SetStateAction,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { updateReviewCaseHtml } from "@/api/task";
import { downloadHtmlFile, downloadPdfFile } from "@/utils";
import {
  findChangedPagesInHtml,
  type ReviewChangeResolvedDetail,
  type RevisionChangeJump,
} from "@lpcp/html-editor/core";
import { PdfHtmlHeader } from "./components/PdfHtmlHeader";
import { useReviewCaseData } from "./hooks/useReviewCaseData";
import { useReviewPageSync } from "./hooks/useReviewPageSync";
import { PdfChangeJumpSelect } from "./components/PdfChangeJumpSelect";
import {
  ReviewHtmlCard,
  type ReviewHtmlCardHandle,
} from "./components/ReviewHtmlCard";
import {
  WtIcon,
  WtNotificationService,
  WtSwitch,
} from "@mache-hangar/components/react";
import "./styles/index.scss";

export default function PreviewPage() {
  const { id: reviewCaseId } = useParams<{ id: string }>();
  const reviewHtmlCardRef = useRef<ReviewHtmlCardHandle | null>(null);
  const {
    selectedReviewFile,
    setSelectedReviewFile,
    pages,
    activePage,
    setActivePage,
    activePageData,
    loading,
    loadError,
  } = useReviewCaseData(reviewCaseId);
  const initialChangeJumps = useMemo(
    () =>
      selectedReviewFile && pages.length
        ? findChangedPagesInHtml(selectedReviewFile.html).sort(
            (left, right) => left.page_number - right.page_number,
          )
        : [],
    [pages.length, selectedReviewFile],
  );
  const changeJumpSourceId = selectedReviewFile?.id;
  const [changeJumpState, setChangeJumpState] = useState<{
    sourceId?: string;
    items: RevisionChangeJump[];
  }>({ items: [] });
  const changeJumps = changeJumpState.sourceId === changeJumpSourceId
    ? changeJumpState.items
    : initialChangeJumps;
  const setChangeJumps = useCallback<
    Dispatch<SetStateAction<RevisionChangeJump[]>>
  >(
    (nextValue) => {
      setChangeJumpState((current) => {
        const currentItems = current.sourceId === changeJumpSourceId
          ? current.items
          : initialChangeJumps;
        return {
          sourceId: changeJumpSourceId,
          items: typeof nextValue === "function"
            ? nextValue(currentItems)
            : nextValue,
        };
      });
    },
    [changeJumpSourceId, initialChangeJumps],
  );
  const [saving, setSaving] = useState(false);
  const [showPdf, setShowPdf] = useState(true);
  const [syncHtmlOnPdfScroll, setSyncHtmlOnPdfScroll] = useState(false);
  const {
    jumpTarget,
    htmlScrollToken,
    resetPageSync,
    handleChangeJump,
    handleHtmlPageSectionClick,
    handlePdfActivePageChange,
    handlePdfPageJump,
  } = useReviewPageSync({
    pages,
    activePage,
    syncHtmlOnPdfScroll,
    setActivePage,
  });

  const refreshChangeJumpsFromHtml = useCallback(
    (html: string, preserveResolved = true) => {
      const items = findChangedPagesInHtml(html).sort(
        (left, right) => left.page_number - right.page_number,
      );

      if (!preserveResolved) {
        setChangeJumps(items);
        return;
      }

      setChangeJumps((currentItems) => {
        const nextByPage = new Map(
          items.map((item) => [item.page_number, item]),
        );
        const currentByPage = new Map(
          currentItems.map((item) => [item.page_number, item]),
        );
        const pageNumbers = Array.from(
          new Set([...currentByPage.keys(), ...nextByPage.keys()]),
        ).sort((left, right) => left - right);

        return pageNumbers.map((pageNumber) => {
          const nextItem = nextByPage.get(pageNumber);
          if (nextItem) {
            return {
              ...nextItem,
              resolved: false,
            };
          }

          const currentItem = currentByPage.get(pageNumber)!;
          return {
            ...currentItem,
            add_count: 0,
            del_count: 0,
            resolved: true,
          };
        });
      });
    },
    [setChangeJumps],
  );

  useEffect(() => {
    resetPageSync();
  }, [resetPageSync, reviewCaseId]);

  const handleReviewChangeResolved = useCallback(
    (detail: ReviewChangeResolvedDetail) => {
      if (!Number.isFinite(detail.pageNumber)) {
        return;
      }

      setChangeJumps((items) =>
        items.map((item) => {
          if (item.page_number !== detail.pageNumber) {
            return item;
          }

          const addCount = Math.max(0, detail.remainingAddCount);
          const delCount = Math.max(0, detail.remainingDelCount);

          return {
            ...item,
            add_count: addCount,
            del_count: delCount,
            resolved: addCount + delCount === 0,
          };
        }),
      );
    },
    [setChangeJumps],
  );

  const handleSaveHtml = useCallback(async () => {
    if (!selectedReviewFile) {
      return;
    }

    setSaving(true);
    try {
      const html = await reviewHtmlCardRef.current?.getCurrentHtml();
      if (!html) {
        return;
      }

      const saveRes = await updateReviewCaseHtml(selectedReviewFile.id, html);
      if (!saveRes.success || !saveRes.data) {
        WtNotificationService.error(saveRes.message || "Failed to save HTML.");
        return;
      }

      setSelectedReviewFile((current) =>
        current && current.id === selectedReviewFile.id
          ? {
              ...current,
              html,
              htmlFileId: saveRes.data.html_file_id,
              htmlFilename: saveRes.data.html_filename,
            }
          : current,
      );
      WtNotificationService.success("HTML saved.");
    } finally {
      setSaving(false);
    }
  }, [selectedReviewFile, setSelectedReviewFile]);

  const handleDownloadHtml = useCallback(async () => {
    if (!selectedReviewFile) {
      return;
    }

    const html = await reviewHtmlCardRef.current?.getCurrentHtml();
    if (!html) {
      return;
    }

    const remainingChangeCount =
      await reviewHtmlCardRef.current?.getRemainingChangeCount();
    if (remainingChangeCount) {
      WtNotificationService.error(
        `Please accept or reject all add/del changes before downloading. Remaining: ${remainingChangeCount}`,
      );
      await reviewHtmlCardRef.current?.focusFirstRemainingChange();
      return;
    }
    downloadHtmlFile(
      html,
      selectedReviewFile.htmlFilename ||
        `${selectedReviewFile.id}.html.review.html`,
    );
  }, [selectedReviewFile]);

  const handleDownloadPdf = useCallback(async () => {
    if (!selectedReviewFile) {
      return;
    }

    const pdfUrl = selectedReviewFile.pdfUrl;
    if (!pdfUrl) {
      return;
    }

    try {
      await downloadPdfFile(
        pdfUrl,
        selectedReviewFile.label || `${selectedReviewFile.id}.pdf`,
      );
    } catch {
      WtNotificationService.error("Failed to download PDF.");
    }
  }, [selectedReviewFile]);

  return (
    <div className="pdf-html-page">
      <PdfHtmlHeader
        activePage={activePage}
        fileLabel={selectedReviewFile?.label}
        pdfUrl={selectedReviewFile?.pdfUrl}
        saving={saving}
        disabled={!selectedReviewFile}
        onDownload={handleDownloadHtml}
        onSave={handleSaveHtml}
        pdfDownload={handleDownloadPdf}
      />

      {loadError ? (
        <div className="pdf-html-alert pdf-html-alert--error" role="alert">
          <strong>Unable to load PDF HTML data</strong>
          <span>{loadError}</span>
        </div>
      ) : null}

      <div className="pdf-html-body">
        {loading ? (
          <div className="pdf-html-loading-overlay">
            <Loading size="medium" />
          </div>
        ) : null}
        <main className="pdf-html-linked-layout">
          <div className="togger-button" onClick={() => setShowPdf(!showPdf)}>
            {showPdf ? (
              <WtIcon name="right_panel_open" size="25px"></WtIcon>
            ) : (
              <WtIcon name="right_panel_close" size="25px"></WtIcon>
            )}
          </div>
          <section
            className={`pdf-panel ${showPdf ? "pdf-panel--visible" : "pdf-panel--hidden"}`}
            aria-hidden={!showPdf}
          >
            <div className="pdf-html-panel-header header-with-select">
              <div className="pdf-html-pdf-title">
                <strong>PDF</strong>
                <label
                  className="pdf-html-scroll-sync-toggle"
                  title="Sync editor when scrolling PDF"
                >
                  <span>Scroll sync</span>
                  <WtSwitch
                    size="small"
                    modelValue={syncHtmlOnPdfScroll}
                    onWtChange={(event) =>
                      setSyncHtmlOnPdfScroll(Boolean(event.detail))
                    }
                  />
                </label>
              </div>
              <div className="pdf-html-pdf-tools">
                <PdfChangeJumpSelect
                  activePage={activePage}
                  changeJumps={changeJumps}
                  onJump={handleChangeJump}
                />
              </div>
            </div>
            <div className="pdf-panel-body">
              <PdfPageStream
                pdfUrl={selectedReviewFile?.pdfUrl}
                runId={selectedReviewFile?.id}
                pages={pages}
                activePage={activePage}
                jumpTarget={jumpTarget}
                onActivePageChange={handlePdfActivePageChange}
                onPageJump={handlePdfPageJump}
              />
            </div>
          </section>

          <div className="html-panel">
            <ReviewHtmlCard
              ref={reviewHtmlCardRef}
              page={activePageData}
              reviewHtmlContent={selectedReviewFile?.html || ""}
              scrollToPageToken={htmlScrollToken}
              onPageSectionClick={handleHtmlPageSectionClick}
              onReviewHtmlChanged={refreshChangeJumpsFromHtml}
              onReviewChangeResolved={handleReviewChangeResolved}
            />
          </div>
        </main>
      </div>
    </div>
  );
}
