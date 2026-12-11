import HtmlEditor, {
  type HtmlEditorElement,
  type HtmlEditorProps,
} from "@/components/editor/HtmlEditor";
import { HtmlEditorPanelBody } from "@/components/editor/HtmlEditorPanel";
import { OverlayScrollbar } from "@/components/common/overlay-scrollbar";
import { useEditorChromeScroll } from "@/hooks/useEditorChromeScroll";
import { notify } from "@/utils/notifications";
import {
  EMPTY_LUNAR_HISTORY_STATE,
  EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  type HtmlEditorMode,
  type LunarSelectionFormattingTagName,
} from "../../editor/index";
import {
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

const editorDocumentSelector =
  ".document-page__editor-document";

type DocumentEditorProps = Readonly<{
  content: string;
  editorMode: HtmlEditorMode;
  modeSwitching: boolean;
  modeDisabled: boolean;
  readOnly?: boolean;
  editorRef: RefObject<HtmlEditorElement | null>;
  onAiEditPreviewChange: NonNullable<
    HtmlEditorProps["onAiEditPreviewChange"]
  >;
  onSelectionContextChange: (
    context: EditorSelectionContext | undefined,
  ) => void;
  onModeChange: (mode: HtmlEditorMode) => Promise<boolean>;
  onContentSnapshotChange?: (html: string) => void;
  onSourceExportError?: NonNullable<HtmlEditorProps["onSourceExportError"]>;
  sectionRef: RefObject<HTMLElement | null>;
}>;

export function DocumentEditor({
  content,
  editorMode,
  modeSwitching,
  modeDisabled,
  readOnly = false,
  editorRef,
  onAiEditPreviewChange,
  onSelectionContextChange,
  onModeChange,
  onContentSnapshotChange,
  onSourceExportError,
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
  const [codeToolbarContainer, setCodeToolbarContainer] = useState<HTMLElement | null>(null);

  useEditorChromeScroll(sectionRef, editorMode, !modeDisabled && !modeSwitching);

  useEffect(() => {
    activeNodeSelectionContextRef.current = undefined;
  }, [content, editorMode]);

  useEffect(() => {
    if (editorMode !== "rich") return;
    const publishSelectionContext = () => {
      const editorRoot = sectionRef.current?.querySelector<HTMLElement>(
        editorDocumentSelector,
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
      editorDocumentSelector,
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
      editorDocumentSelector,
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
    if (readOnly) return;
    if (!(await editorRef.current?.toggleInlineFormatting(tagName))) {
      return;
    }
    const nextFormatting = await editorRef.current
      ?.getSelectionFormattingState();
    if (nextFormatting) {
      setFormatting(nextFormatting);
    }
  };

  const handleTableCommand = async (command: TableCommand) => {
    if (readOnly) return;
    if (!(await editorRef.current?.runTableCommand(command))) {
      notify.warning('This table change could not be applied. Check the selected cells.');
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
        readOnly={readOnly}
        formatting={formatting}
        history={history}
        table={table}
        onTableCommand={command => void handleTableCommand(command)}
        onHistory={action => {
          if (!readOnly) void editorRef.current?.[action]();
        }}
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
        <HtmlEditorPanelBody className="document-page__editor-body">
          <HtmlEditor
            ref={editorRef}
            codeToolbarContainer={codeToolbarContainer}
            richEditorClass="document-page__editor-document"
            content={content}
            readOnly={readOnly}
            selectionMenuVisible={false}
            showSectionTags
            onAiEditPreviewChange={onAiEditPreviewChange}
            onSelectionFormattingChange={setFormatting}
            onHistoryStateChange={setHistory}
            onTableStateChange={setTable}
            onContentSnapshotChange={onContentSnapshotChange}
            onSourceExportError={(detail) => {
              onSourceExportError?.(detail);
              notify.error(detail.message);
            }}
          />
        </HtmlEditorPanelBody>
      </div>
      {/* CodeMirror uses native scrollbars to expose horizontal overflow. */}
      <OverlayScrollbar
        wrapRef={sectionRef}
        targetSelector=".html-editor__pane--active:not(.html-editor__code)"
      />
      <TableToolbar rootRef={sectionRef} state={table} disabled={readOnly || modeDisabled || editorMode !== 'rich'}
        onCommand={command => void handleTableCommand(command)} />
    </section>
  );
}
