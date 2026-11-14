import HtmlEditor from "@/components/HtmlEditor";
import {
  HtmlEditorPanel,
  HtmlEditorPanelBody,
  HtmlEditorPanelEmpty,
  HtmlEditorPanelHeader,
} from "@/components/HtmlEditor/HtmlEditorPanel";
import { WtNotificationService, WtTabBar, WtHeatBar, WtIcon, type HeatItemData } from "@mache-hangar/components/react";
import type {
  HtmlEditorMode,
  ReviewChangeResolvedDetail,
  SelectionMenuActionDetail,
} from "../../../editor/index";
import type { ReviewPageImage } from "@/components/PdfPageStream/types";
import {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type ComponentPropsWithRef,
  type Ref,
} from "react";

import { copyTextToClipboard, waitForDOMComplete } from "@/utils";
import type { HtmlEditorElement } from "@/components/HtmlEditor";

const htmlEditorModeTabs = [
  { label: "Rich Text Editor", value: "rich" },
  { label: "Code Editor", value: "raw" },
];

const reviewHeatContainerSelector = ".html-editor-panel__document";
const reviewChangeSelector = "add, del";

const reviewHeatItemOptions: HeatItemData[] = [
  {
    targetSelector: "add",
    color: "#667eea",
    height: 2,
    tooltip: "Add",
    mode: "inner",
  },
  {
    targetSelector: "del",
    color: "#764ba2",
    height: 2,
    tooltip: "Del",
    mode: "inner",
  },
];

function getExistingReviewHeatItems() {
  const editorScrollContainer = document.querySelector(reviewHeatContainerSelector);
  if (!editorScrollContainer) {
    return [];
  }

  return reviewHeatItemOptions.filter(({ targetSelector }) =>
    editorScrollContainer.querySelector(targetSelector),
  );
}

function getReviewChangeElements(root: HTMLElement | null) {
  const editorScrollContainer = root?.querySelector<HTMLElement>(reviewHeatContainerSelector);
  if (!editorScrollContainer) {
    return [];
  }

  return Array.from(
    editorScrollContainer.querySelectorAll<HTMLElement>(reviewChangeSelector),
  );
}

function getElementTopInContainer(element: HTMLElement, container: HTMLElement) {
  const elementRect = element.getBoundingClientRect();
  const containerRect = container.getBoundingClientRect();
  return elementRect.top - containerRect.top + container.scrollTop;
}

export type ReviewHtmlCardHandle = {
  getCurrentHtml: () => Promise<string>;
  getRemainingChangeCount: () => Promise<number>;
  focusFirstRemainingChange: () => Promise<void>;
};

type ReviewHtmlCardProps = {
  page?: ReviewPageImage;
  reviewHtmlContent: string;
  scrollToPageToken?: number;
  onPageSectionClick: (pageNumber: number) => void;
  onReviewHtmlChanged: (html: string) => void;
  onReviewChangeResolved: (detail: ReviewChangeResolvedDetail) => void;
};

type WtHeatBarInstance = NonNullable<
  ComponentPropsWithRef<typeof WtHeatBar>["ref"]
> extends Ref<infer R>
  ? R
  : never;

function ReviewHtmlTitle({
  editorMode,
  onEditorModeChange,
  onReviewNavigate,
  page,
}: {
  editorMode: HtmlEditorMode;
  onEditorModeChange: (mode: HtmlEditorMode) => void;
  onReviewNavigate: (direction: "previous" | "next") => void;
  page?: ReviewPageImage;
}) {
  return (
    <div className="html-editor-panel__title-bar">
      <div className="html-editor-panel__title">
        <strong>Review HTML</strong>
        {page ? (
          <span className="html-editor-panel__page-tag">
            Page {page.page_number}
          </span>
        ) : null}

        <div className="to-next-review">
          <button
            className="to-next-review__button"
            type="button"
            onClick={() => onReviewNavigate("previous")}
          >
            <WtIcon name="arrow_back_ios" size={"12"} />
            Previous
          </button>
          <button
            className="to-next-review__button"
            type="button"
            onClick={() => onReviewNavigate("next")}
          >
            Next <WtIcon name="arrow_forward_ios" size={"12"} />
          </button>
        </div>
      </div>
      <WtTabBar
        className="html-editor-panel__tabs"
        list={htmlEditorModeTabs}
        activeValue={editorMode}
        onWtChange={(event) => {
          const nextMode = event.detail?.value;
          if (nextMode === "rich" || nextMode === "raw") {
            onEditorModeChange(nextMode);
          }
        }}
      />
    </div>
  );
}

export const ReviewHtmlCard = forwardRef<
  ReviewHtmlCardHandle,
  ReviewHtmlCardProps
>(function ReviewHtmlCard(
  {
    page,
    reviewHtmlContent,
    scrollToPageToken,
    onPageSectionClick,
    onReviewHtmlChanged,
    onReviewChangeResolved,
  },
  ref,
) {
  const rootRef = useRef<HTMLElement | null>(null);
  const wtHeatBarRef = useRef<WtHeatBarInstance | null>(null);
  const htmlEditorRef = useRef<HtmlEditorElement | null>(null);
  const activeReviewChangeIndexRef = useRef<number | undefined>(undefined);
  const [editorMode, setEditorMode] = useState<HtmlEditorMode>("rich");
  const [heatItemData, setHeatItemData] = useState<HeatItemData[]>([]);
  const [heatBarRenderKey, setHeatBarRenderKey] = useState(0);
  const hasPage = Boolean(page);

  const refreshHeatBar = useCallback(async (mode: HtmlEditorMode) => {
    if (!hasPage || mode !== "rich") {
      setHeatItemData([]);
      return;
    }

    await waitForDOMComplete({ waitDomClassName: reviewHeatContainerSelector });
    const nextHeatItemData = getExistingReviewHeatItems();
    setHeatItemData(nextHeatItemData);
    setHeatBarRenderKey((key) => key + 1);
    activeReviewChangeIndexRef.current = undefined;
  }, [hasPage]);

  useEffect(() => {
    const timeoutId = globalThis.setTimeout(() => {
      setEditorMode("rich");
      void refreshHeatBar("rich");
    }, 0);
    return () => globalThis.clearTimeout(timeoutId);
  }, [refreshHeatBar, reviewHtmlContent]);

  const handleEditorModeChange = useCallback((mode: HtmlEditorMode) => {
    const timeoutId = setTimeout(async () => {
      const didChangeMode = await htmlEditorRef.current?.setEditorMode(mode);
      if (!didChangeMode) {
        setEditorMode("rich");
        await refreshHeatBar("rich");
        clearTimeout(timeoutId);
        return;
      }
      setEditorMode(mode);
      if (mode === "rich") {
        const html = await htmlEditorRef.current?.getHtml();
        if (html) {
          onReviewHtmlChanged(html);
        }
      }
      await refreshHeatBar(mode);
      clearTimeout(timeoutId);
    }, 100);
  }, [onReviewHtmlChanged, refreshHeatBar]);

  const handleReviewNavigate = useCallback(
    async (direction: "previous" | "next") => {
      if (editorMode !== "rich") {
        handleEditorModeChange("rich");
      }

      const root = rootRef.current;
      const editorScrollContainer = root?.querySelector<HTMLElement>(reviewHeatContainerSelector);
      const changes = getReviewChangeElements(root);
      if (!editorScrollContainer || changes.length === 0) {
        return;
      }

      const currentIndex = activeReviewChangeIndexRef.current;
      const nextIndex = currentIndex === undefined
        ? direction === "next"
          ? 0
          : changes.length - 1
        : direction === "next"
          ? (currentIndex + 1) % changes.length
          : (currentIndex - 1 + changes.length) % changes.length;
      const target = changes[nextIndex];
      const targetTop = getElementTopInContainer(target, editorScrollContainer);
      const scrollTop = Math.max(
        0,
        targetTop - editorScrollContainer.clientHeight / 2,
      );

      activeReviewChangeIndexRef.current = nextIndex;
      editorScrollContainer.scrollTo({ top: scrollTop, behavior: "smooth" });
    },
    [editorMode, handleEditorModeChange],
  );

  const handleSelectionMenuAction = useCallback(
    async (detail: SelectionMenuActionDetail) => {
      if (detail.action === "link" && detail.url) {
        try {
          await copyTextToClipboard(detail.url);
          WtNotificationService.success("Link copied");
        } catch {
          WtNotificationService.error("Failed to copy link");
        }
      }
    },
    [],
  );

  const handleReviewChangeResolved = useCallback(
    (detail: ReviewChangeResolvedDetail) => {
      onReviewChangeResolved(detail);
      void refreshHeatBar(editorMode);
    },
    [editorMode, onReviewChangeResolved, refreshHeatBar],
  );

  useImperativeHandle(
    ref,
    () => ({
      async getCurrentHtml() {
        return htmlEditorRef.current?.getHtml() || reviewHtmlContent;
      },
      async getRemainingChangeCount() {
        return htmlEditorRef.current?.getRemainingChangeCount() || 0;
      },
      async focusFirstRemainingChange() {
        await htmlEditorRef.current?.focusFirstRemainingChange();
      },
    }),
    [reviewHtmlContent],
  );

  const showHeatBar = page && editorMode === "rich" && heatItemData.length > 0;

  return (
    <HtmlEditorPanel ref={rootRef}>
      <HtmlEditorPanelHeader>
        <ReviewHtmlTitle
          editorMode={editorMode}
          onEditorModeChange={handleEditorModeChange}
          onReviewNavigate={handleReviewNavigate}
          page={page}
        />
      </HtmlEditorPanelHeader>
      <HtmlEditorPanelBody withHeatBar={Boolean(showHeatBar)}>
        {!page ? (
          <HtmlEditorPanelEmpty>No review HTML page</HtmlEditorPanelEmpty>
        ) : (
          <HtmlEditor
            ref={htmlEditorRef}
            richEditorClass="html-editor-panel__document"
            content={reviewHtmlContent}
            activePageNumber={page.page_number}
            scrollToPageToken={scrollToPageToken}
            showPageMarkers
            onPageSectionClick={onPageSectionClick}
            onReviewChangeResolved={handleReviewChangeResolved}
            onSelectionMenuAction={handleSelectionMenuAction}
            onSourceExportError={(detail) => {
              WtNotificationService.error(detail.message);
            }}
          />
        )}
        {showHeatBar ? (
          <WtHeatBar
            key={heatBarRenderKey}
            ref={wtHeatBarRef}
            containerSelector={reviewHeatContainerSelector}
            heatItemData={heatItemData}
            blinkClass="review-change--attention"
          ></WtHeatBar>
        ) : null}
      </HtmlEditorPanelBody>
    </HtmlEditorPanel>
  );
});
