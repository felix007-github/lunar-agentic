import HtmlEditor, {
  type HtmlEditorElement,
  type HtmlEditorProps,
} from "@/components/editor/HtmlEditor";
import { HtmlEditorPanelBody } from "@/components/editor/HtmlEditorPanel";
import { OverlayScrollbar } from "@/components/common/overlay-scrollbar";
import { useEditorChromeScroll } from "@/hooks/useEditorChromeScroll";
import { waitForDOMComplete } from "@/utils/dom-ready";
import {
  WtHeatBar,
  WtNotificationService,
  type HeatItemData,
} from "@mache-hangar/components/react";
import {
  EMPTY_LUNAR_HISTORY_STATE,
  EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  type HtmlEditorMode,
  type LunarSelectionFormattingTagName,
} from "../../editor/index";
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
} from "../../types/editor-selection";
import { EditorToolbar } from "./toolbar/EditorToolbar";
import { TableToolbar } from "@mache-hangar/lunar-editor-react/extensions/table-ui";
import "@mache-hangar/lunar-editor-react/extensions/table-ui.css";
import { EMPTY_TABLE_STATE, type TableCommand } from '@mache-hangar/lunar-editor-react/extensions/table';
import "./styles.scss";
import "./editor-table-theme.scss";

const editorHeatContainerSelector =
  ".document-page__editor-document";

const editorHeatItemOptions: HeatItemData[] = [
  {
    targetSelector: "add",
    color: "#3b8066",
    height: 2,
    tooltip: "Add",
    mode: "inner",
  },
  {
    targetSelector: "del",
    color: "#b25a51",
    height: 2,
    tooltip: "Del",
    mode: "inner",
  },
];

type DocumentEditorProps = Readonly<{
  content: string;
  editorMode: HtmlEditorMode;
  modeSwitching: boolean;
  modeDisabled: boolean;
  editorRef: RefObject<HtmlEditorElement | null>;
  onAiEditPreviewChange: NonNullable<
    HtmlEditorProps["onAiEditPreviewChange"]
  >;
  onSelectionContextChange: (
    context: EditorSelectionContext | undefined,
  ) => void;
  onModeChange: (mode: HtmlEditorMode) => Promise<boolean>;
  sectionRef: RefObject<HTMLElement | null>;
}>;

export function DocumentEditor({
  content,
  editorMode,
  modeSwitching,
  modeDisabled,
  editorRef,
  onAiEditPreviewChange,
  onSelectionContextChange,
  onModeChange,
  sectionRef,
}: DocumentEditorProps) {
  const activeNodeSelectionContextRef = useRef<
    EditorSelectionContext | undefined
  >(undefined);
  const [formatting, setFormatting] = useState(
    EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  );
  const [history, setHistory] = useState(EMPTY_LUNAR_HISTORY_STATE);
  const [table, setTable] = useState(EMPTY_TABLE_STATE);
  const [heatItemData, setHeatItemData] = useState<HeatItemData[]>([]);
  const [heatBarRenderKey, setHeatBarRenderKey] = useState(0);
  const [codeToolbarContainer, setCodeToolbarContainer] = useState<HTMLElement | null>(null);

  useEditorChromeScroll(sectionRef, editorMode, !modeDisabled && !modeSwitching);

  const refreshHeatBar = useCallback(async () => {
    if (!content || editorMode !== "rich") {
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
  }, [content, editorMode, sectionRef]);

  useEffect(() => {
    const frameId = window.requestAnimationFrame(() => {
      void refreshHeatBar();
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [content, refreshHeatBar]);

  useEffect(() => {
    activeNodeSelectionContextRef.current = undefined;
  }, [content, editorMode]);

  useEffect(() => {
    if (editorMode !== "rich") return;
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
  }, [editorMode, onSelectionContextChange, sectionRef]);

  const handleNodeSelectionClickCapture = (
    event: ReactMouseEvent<HTMLElement>,
  ) => {
    if (editorMode !== "rich") return;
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

  const showHeatBar = editorMode === "rich" && heatItemData.length > 0;
  const handleTableCommand = async (command: TableCommand) => {
    if (!(await editorRef.current?.runTableCommand(command))) {
      WtNotificationService.warning('This table change could not be applied. Check the selected cells.');
    }
  };

  return (
    <section
      ref={sectionRef}
      className="document-page__editor"
      aria-label="Document editor"
      onClickCapture={handleNodeSelectionClickCapture}
      onPointerDownCapture={handleEditorPointerDownCapture}
    >
      <EditorToolbar
        codeToolbarRef={setCodeToolbarContainer}
        editorMode={editorMode}
        modeSwitching={modeSwitching}
        modeDisabled={modeDisabled}
        formatting={formatting}
        history={history}
        table={table}
        onTableCommand={command => void handleTableCommand(command)}
        onHistory={action => void editorRef.current?.[action]()}
        onFormat={tagName => void handleFormat(tagName)}
        onModeChange={onModeChange}
      />
      <div
        id="document-content-panel"
        className="document-page__content-panel"
        role="tabpanel"
        aria-labelledby="document-editor-view-tabs"
        aria-busy={modeSwitching}
      >
        <HtmlEditorPanelBody
          className="document-page__editor-body"
          withHeatBar={showHeatBar}
        >
          <HtmlEditor
            ref={editorRef}
            codeToolbarContainer={codeToolbarContainer}
            richEditorClass="document-page__editor-document"
            content={content}
            selectionMenuVisible={false}
            showSectionTags
            onAiEditPreviewChange={onAiEditPreviewChange}
            onReviewChangeResolved={() => {
              void refreshHeatBar();
            }}
            onSelectionFormattingChange={setFormatting}
            onHistoryStateChange={setHistory}
            onTableStateChange={setTable}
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
      {/* CodeMirror uses native scrollbars to expose horizontal overflow. */}
      <OverlayScrollbar
        wrapRef={sectionRef}
        targetSelector=".html-editor__pane--active:not(.html-editor__code)"
      />
      <TableToolbar rootRef={sectionRef} state={table} disabled={modeDisabled || editorMode !== 'rich'}
        onCommand={command => void handleTableCommand(command)} />
    </section>
  );
}
