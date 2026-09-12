import {
  createElement,
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
} from "react";
import type { ComponentType, RefAttributes } from "react";
import { WtHtmlEditor } from "@lpcp/html-editor/react";
import type {
  AiEditPreviewActionResult,
  AiEditPreviewSnapshot,
  AiEditorContextResult,
  AiRetrievalCatalogResult,
  CreateAiEditPreviewResult,
  CreateAiEditorContextOptions,
  HtmlEditorMode,
  HtmlSourceCheckpointChangeDetail,
  HtmlSourceHistoryState,
  LunarSourceExportErrorDetail,
  LunarSourceStatusDetail,
  LunarSelectionFormattingState,
  LunarSelectionFormattingTagName,
  ReviewChangeResolvedDetail,
  RichEditorNodeClickDetail,
  SelectionMenuActionDetail,
} from "@lpcp/html-editor/core";

export type HtmlEditorElement = HTMLElement & {
  getHtml: () => Promise<string>;
  getRemainingChangeCount: () => Promise<number>;
  focusFirstRemainingChange: () => Promise<void>;
  revealTarget: (target: RichEditorNodeClickDetail) => Promise<boolean>;
  setEditorMode: (mode: HtmlEditorMode) => Promise<boolean>;
  restoreLastSynchronizedSource: () => Promise<boolean>;
  getSourceHistoryState: () => Promise<HtmlSourceHistoryState>;
  undoSourceCheckpoint: () => Promise<boolean>;
  redoSourceCheckpoint: () => Promise<boolean>;
  getSelectionFormattingState: () =>
    Promise<LunarSelectionFormattingState>;
  toggleInlineFormatting: (
    tagName: LunarSelectionFormattingTagName,
  ) => Promise<boolean>;
  getAiContext: (
    options?: CreateAiEditorContextOptions,
  ) => Promise<AiEditorContextResult>;
  getAiRetrievalCatalog: () => Promise<AiRetrievalCatalogResult>;
  holdAiSelection: () => Promise<boolean>;
  releaseAiSelection: () => Promise<boolean>;
  previewAiEditProposal: (
    proposal: unknown,
    requestId: string,
  ) => Promise<CreateAiEditPreviewResult>;
  getAiEditPreview: () => Promise<AiEditPreviewSnapshot>;
  revealAiEditPreviewChange: (operationId: string) => Promise<boolean>;
  acceptAiEditPreview: () => Promise<AiEditPreviewActionResult>;
  rejectAiEditPreview: () => Promise<AiEditPreviewActionResult>;
};

export type HtmlEditorProps = {
  content: string;
  activePageNumber?: number;
  scrollToPageToken?: number;
  className?: string;
  showPageMarkers?: boolean;
  showSectionTags?: boolean;
  selectionMenuVisible?: boolean;
  onPageSectionClick?: (pageNumber: number) => void;
  onReviewChangeResolved?: (detail: ReviewChangeResolvedDetail) => void;
  onSelectionMenuAction?: (detail: SelectionMenuActionDetail) => void;
  onEditorNodeClick?: (detail: RichEditorNodeClickDetail) => void;
  onSourceStateChange?: (detail: LunarSourceStatusDetail) => void;
  onSourceExportError?: (detail: LunarSourceExportErrorDetail) => void;
  onSourceCheckpointChange?: (detail: HtmlSourceCheckpointChangeDetail) => void;
  onAiEditPreviewChange?: (detail: AiEditPreviewSnapshot) => void;
  onSelectionFormattingChange?: (
    detail: LunarSelectionFormattingState,
  ) => void;
};

type HtmlEditorComponentProps = Omit<
  HtmlEditorProps,
  | "className"
  | "onPageSectionClick"
  | "onReviewChangeResolved"
  | "onSelectionMenuAction"
  | "onEditorNodeClick"
  | "onSourceStateChange"
  | "onSourceExportError"
  | "onSourceCheckpointChange"
  | "onAiEditPreviewChange"
  | "onSelectionFormattingChange"
> & {
  richEditorClass?: string;
  onPageSectionClick?: (event: CustomEvent<number>) => void;
  onReviewChangeResolved?: (event: CustomEvent<ReviewChangeResolvedDetail>) => void;
  onSelectionMenuAction?: (event: CustomEvent<SelectionMenuActionDetail>) => void;
  onEditorNodeClick?: (event: CustomEvent<RichEditorNodeClickDetail>) => void;
  onSourceStateChange?: (event: CustomEvent<LunarSourceStatusDetail>) => void;
  onSourceExportError?: (event: CustomEvent<LunarSourceExportErrorDetail>) => void;
  onSourceCheckpointChange?: (event: CustomEvent<HtmlSourceCheckpointChangeDetail>) => void;
  onSelectionFormattingChange?: (
    event: CustomEvent<LunarSelectionFormattingState>
  ) => void;
};

const HtmlEditorComponent = WtHtmlEditor as unknown as ComponentType<
  HtmlEditorComponentProps & RefAttributes<HtmlEditorElement>
>;

const HtmlEditor = forwardRef<HtmlEditorElement, HtmlEditorProps>(function HtmlEditor(
  {
    className,
    onPageSectionClick,
    onReviewChangeResolved,
    onSelectionMenuAction,
    onEditorNodeClick,
    onSourceStateChange,
    onSourceExportError,
    onSourceCheckpointChange,
    onAiEditPreviewChange,
    onSelectionFormattingChange,
    ...props
  },
  ref,
) {
  const elementRef = useRef<HtmlEditorElement | null>(null);
  useImperativeHandle(ref, () => elementRef.current as HtmlEditorElement);

  useEffect(() => {
    const element = elementRef.current;
    if (!element) {
      return;
    }
    const handleSourceStateChange = (event: Event) => {
      onSourceStateChange?.((event as CustomEvent<LunarSourceStatusDetail>).detail);
    };
    const handleSourceExportError = (event: Event) => {
      onSourceExportError?.((event as CustomEvent<LunarSourceExportErrorDetail>).detail);
    };
    const handleSourceCheckpointChange = (event: Event) => {
      onSourceCheckpointChange?.(
        (event as CustomEvent<HtmlSourceCheckpointChangeDetail>).detail,
      );
    };
    const handleAiEditPreviewChange = (event: Event) => {
      onAiEditPreviewChange?.(
        (event as CustomEvent<AiEditPreviewSnapshot>).detail,
      );
    };
    const handleEditorNodeClick = (event: Event) => {
      onEditorNodeClick?.(
        (event as CustomEvent<RichEditorNodeClickDetail>).detail,
      );
    };
    element.addEventListener("sourceStateChange", handleSourceStateChange);
    element.addEventListener("sourceExportError", handleSourceExportError);
    element.addEventListener("sourceCheckpointChange", handleSourceCheckpointChange);
    element.addEventListener("aiEditPreviewChange", handleAiEditPreviewChange);
    element.addEventListener("editorNodeClick", handleEditorNodeClick);
    return () => {
      element.removeEventListener("sourceStateChange", handleSourceStateChange);
      element.removeEventListener("sourceExportError", handleSourceExportError);
      element.removeEventListener("sourceCheckpointChange", handleSourceCheckpointChange);
      element.removeEventListener("aiEditPreviewChange", handleAiEditPreviewChange);
      element.removeEventListener("editorNodeClick", handleEditorNodeClick);
    };
  }, [
    onAiEditPreviewChange,
    onEditorNodeClick,
    onSourceCheckpointChange,
    onSourceExportError,
    onSourceStateChange,
  ]);

  return createElement(HtmlEditorComponent, {
    ...props,
    ref: elementRef,
    richEditorClass: className,
    onPageSectionClick: (event: CustomEvent<number>) => {
      onPageSectionClick?.(event.detail);
    },
    onReviewChangeResolved: (event: CustomEvent<ReviewChangeResolvedDetail>) => {
      onReviewChangeResolved?.(event.detail);
    },
    onSelectionMenuAction: (event: CustomEvent<SelectionMenuActionDetail>) => {
      onSelectionMenuAction?.(event.detail);
    },
    onSelectionFormattingChange: (
      event: CustomEvent<LunarSelectionFormattingState>,
    ) => {
      onSelectionFormattingChange?.(event.detail);
    },
  });
});

export default HtmlEditor;
