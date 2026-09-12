import HtmlEditor, {
  type HtmlEditorElement,
  type HtmlEditorProps,
} from "@/components/HtmlEditor";
import { HtmlEditorPanelBody } from "@/components/HtmlEditor/HtmlEditorPanel";
import { OverlayScrollbar } from "@/components/OverlayScrollbar";
import { waitForDOMComplete } from "@/utils";
import {
  WtHeatBar,
  WtNotificationService,
  type HeatItemData,
} from "@lpcp/components/react";
import {
  EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  type LunarSelectionFormattingTagName,
} from "@lpcp/html-editor/core";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from "react";
import {
  getEditorSelectionContext,
  isSelectionInsideEditor,
  resolveEditorNodeSelectionContext,
  type EditorSelectionContext,
} from "./selection-context";
import { EditorToolbar } from "./toolbar/EditorToolbar";
import "./styles.scss";

const editorHeatContainerSelector =
  ".document-page__editor-document";

const editorHeatItemOptions: HeatItemData[] = [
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

type DocumentEditorProps = Readonly<{
  content: string;
  editorRef: RefObject<HtmlEditorElement | null>;
  onAiEditPreviewChange: NonNullable<
    HtmlEditorProps["onAiEditPreviewChange"]
  >;
  onEditorNodeClick: NonNullable<HtmlEditorProps["onEditorNodeClick"]>;
  onSelectionContextChange: (
    context: EditorSelectionContext | undefined,
  ) => void;
  onOpenRawPreview: () => void;
  sectionRef: RefObject<HTMLElement | null>;
}>;

export function DocumentEditor({
  content,
  editorRef,
  onAiEditPreviewChange,
  onEditorNodeClick,
  onSelectionContextChange,
  onOpenRawPreview,
  sectionRef,
}: DocumentEditorProps) {
  const activeNodeSelectionContextRef = useRef<
    EditorSelectionContext | undefined
  >(undefined);
  const [formatting, setFormatting] = useState(
    EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  );
  const [heatItemData, setHeatItemData] = useState<HeatItemData[]>([]);
  const [heatBarRenderKey, setHeatBarRenderKey] = useState(0);

  const refreshHeatBar = useCallback(async () => {
    if (!content) {
      setHeatItemData([]);
      return;
    }

    await waitForDOMComplete({
      waitDomClassName: editorHeatContainerSelector,
    });
    const editor = sectionRef.current?.querySelector(
      editorHeatContainerSelector,
    );
    const nextItems = editor
      ? editorHeatItemOptions.filter(({ targetSelector }) =>
          editor.querySelector(targetSelector),
        )
      : [];
    setHeatItemData(nextItems);
    setHeatBarRenderKey((key) => key + 1);
  }, [content, sectionRef]);

  useEffect(() => {
    const frameId = window.requestAnimationFrame(() => {
      void refreshHeatBar();
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [content, refreshHeatBar]);

  useEffect(() => {
    activeNodeSelectionContextRef.current = undefined;
  }, [content]);

  useEffect(() => {
    const publishSelectionContext = () => {
      const editorRoot = sectionRef.current?.querySelector<HTMLElement>(
        editorHeatContainerSelector,
      );
      const selection = window.getSelection();
      if (isSelectionInsideEditor(selection, editorRoot)) {
        if (activeNodeSelectionContextRef.current) {
          return;
        }
        onSelectionContextChange(
          getEditorSelectionContext(selection, editorRoot),
        );
      }
    };

    document.addEventListener("selectionchange", publishSelectionContext);
    return () =>
      document.removeEventListener("selectionchange", publishSelectionContext);
  }, [onSelectionContextChange, sectionRef]);

  const handleNodeSelectionClickCapture = (
    event: ReactMouseEvent<HTMLElement>,
  ) => {
    const editorRoot = sectionRef.current?.querySelector<HTMLElement>(
      editorHeatContainerSelector,
    );
    const result = resolveEditorNodeSelectionContext(event.target, editorRoot);
    if (result.matched) {
      activeNodeSelectionContextRef.current = result.context;
      onSelectionContextChange(result.context);
      return;
    }
    activeNodeSelectionContextRef.current = undefined;
    onSelectionContextChange(
      getEditorSelectionContext(window.getSelection(), editorRoot),
    );
  };

  const handleEditorPointerDownCapture = (
    event: ReactPointerEvent<HTMLElement>,
  ) => {
    const editorRoot = sectionRef.current?.querySelector<HTMLElement>(
      editorHeatContainerSelector,
    );
    const target = event.target instanceof Element
      ? event.target
      : event.target instanceof Node
        ? event.target.parentElement
        : null;
    if (
      target &&
      editorRoot?.contains(target) &&
      !target.closest(".data-type-tag")
    ) {
      activeNodeSelectionContextRef.current = undefined;
    }
  };

  const handleFormat = async (tagName: LunarSelectionFormattingTagName) => {
    if (!(await editorRef.current?.toggleInlineFormatting(tagName))) {
      return;
    }
    const nextFormatting = await editorRef.current
      ?.getSelectionFormattingState();
    if (nextFormatting) {
      setFormatting(nextFormatting);
    }
  };

  const showHeatBar = heatItemData.length > 0;

  return (
    <section
      ref={sectionRef}
      className="document-page__editor"
      aria-label="Document editor"
      onClickCapture={handleNodeSelectionClickCapture}
      onPointerDownCapture={handleEditorPointerDownCapture}
    >
      <EditorToolbar
        formatting={formatting}
        onFormat={tagName => void handleFormat(tagName)}
        onOpenRawPreview={onOpenRawPreview}
      />
      <div
        id="document-content-panel"
        className="document-page__content-panel"
      >
        <HtmlEditorPanelBody
          className="document-page__editor-body"
          withHeatBar={showHeatBar}
        >
          <HtmlEditor
            ref={editorRef}
            className="document-page__editor-document"
            content={content}
            selectionMenuVisible={false}
            showSectionTags
            onAiEditPreviewChange={onAiEditPreviewChange}
            onEditorNodeClick={onEditorNodeClick}
            onReviewChangeResolved={() => {
              void refreshHeatBar();
            }}
            onSelectionFormattingChange={setFormatting}
            onSourceExportError={(detail) =>
              WtNotificationService.error(detail.message)
            }
          />
          {showHeatBar ? (
            <WtHeatBar
              key={heatBarRenderKey}
              blinkClass="review-change--attention"
              containerSelector={editorHeatContainerSelector}
              heatItemData={heatItemData}
            />
          ) : null}
        </HtmlEditorPanelBody>
      </div>
      <OverlayScrollbar
        wrapRef={sectionRef}
        targetSelector=".html-editor__pane--active"
      />
    </section>
  );
}
