import { WtIcon, WtTabBar } from "@mache-hangar/components/react";
import { UiButton } from "../../common/UiButton";
import { useState, type Ref } from "react";
import type {
  HtmlEditorMode,
  LunarSelectionFormattingState,
  LunarSelectionFormattingTagName,
  LunarHistoryState,
} from "../../../editor/index";
import "./styles.scss";
import type { TableCommand, TableState } from '@mache-hangar/lunar-editor-react/extensions/table';
import { InsertTableButton } from "@mache-hangar/lunar-editor-react/extensions/table-ui";

type EditorToolbarTool = Readonly<{
  icon: string;
  label: string;
  formattingTag?: LunarSelectionFormattingTagName;
  historyAction?: "undo" | "redo";
}>;

const editorToolGroups: readonly Readonly<{
  label: string;
  tools: readonly EditorToolbarTool[];
}>[] = [
  {
    label: "History",
    tools: [
      { icon: "undo", label: "Undo", historyAction: "undo" },
      { icon: "redo", label: "Redo", historyAction: "redo" },
    ],
  },
  {
    label: "Text formatting",
    tools: [
      { icon: "format_bold", label: "Bold", formattingTag: "b" },
      { icon: "format_italic", label: "Italic", formattingTag: "i" },
      { icon: "format_underlined", label: "Underline", formattingTag: "u" },
      {
        icon: "format_strikethrough",
        label: "Strikethrough",
        formattingTag: "s",
      },
      {
        icon: "format_superscript",
        label: "Superscript",
        formattingTag: "sup",
      },
      {
        icon: "format_subscript",
        label: "Subscript",
        formattingTag: "sub",
      },
    ],
  },
] as const;

const editorModes: { value: HtmlEditorMode; label: string }[] = [
  { value: "rich", label: "Rich Text Editor" },
  { value: "raw", label: "Raw Editor" },
  { value: "preview", label: "Preview" },
];

type EditorToolbarProps = Readonly<{
  editorMode: HtmlEditorMode;
  codeToolbarRef?: Ref<HTMLDivElement>;
  modeSwitching: boolean;
  modeDisabled: boolean;
  readOnly?: boolean;
  formatting: LunarSelectionFormattingState;
  history: LunarHistoryState;
  table: TableState;
  onTableCommand: (command: TableCommand) => void;
  onHistory: (action: "undo" | "redo") => void;
  onFormat: (tagName: LunarSelectionFormattingTagName) => void;
  onModeChange: (mode: HtmlEditorMode) => Promise<boolean>;
}>;

export function EditorToolbar({
  editorMode,
  codeToolbarRef,
  modeSwitching,
  modeDisabled,
  readOnly = false,
  formatting,
  history,
  table,
  onTableCommand,
  onHistory,
  onFormat,
  onModeChange,
}: EditorToolbarProps) {
  const [modeRequest, setModeRequest] = useState(0);
  const editingDisabled = modeDisabled || readOnly;

  const changeMode = async (mode: HtmlEditorMode) => {
    if (modeDisabled) return;
    if (!(await onModeChange(mode))) {
      // WtTabBar selects on click; restore the confirmed mode if switching was refused.
      setModeRequest(request => request + 1);
    }
  };

  return (
    <nav
      className="document-editor-toolbar"
      aria-label="Editor toolbar"
    >
      {editorMode === "rich" ? (
      <div className="document-editor-toolbar__tools">
        {editorToolGroups.map((group) => (
          <div
            key={group.label}
            className="document-editor-toolbar__group"
            role="group"
            aria-label={group.label}
          >
            {group.tools.map((tool) => {
              const formattingTag = tool.formattingTag;
              const historyAction = tool.historyAction;
              const formattingValue = formattingTag
                ? formatting.tags[formattingTag]
                : undefined;
              const formattingDisabled = Boolean(formattingTag) &&
                !formatting.available;
              const disabled = editingDisabled || formattingDisabled || (historyAction === "undo"
                ? !history.canUndo
                : historyAction === "redo" && !history.canRedo);
              const buttonClassName = [
                "document-editor-toolbar__button",
                formattingValue === "active"
                  ? "document-editor-toolbar__button--active"
                  : "",
                formattingValue === "mixed"
                  ? "document-editor-toolbar__button--mixed"
                  : "",
              ].filter(Boolean).join(" ");
              return (
                <UiButton
                  key={tool.label}
                  plain
                  size="small"
                  className={buttonClassName}
                  aria-label={tool.label}
                  aria-pressed={formattingTag
                    ? formattingValue === "mixed"
                      ? "mixed"
                      : formattingValue === "active"
                    : undefined}
                  disabled={disabled}
                  title={tool.label}
                  onMouseDown={event => event.preventDefault()}
                  onPress={() => {
                    if (historyAction) onHistory(historyAction);
                    else if (formattingTag) onFormat(formattingTag);
                  }}
                >
                  <span slot="before" aria-hidden="true">
                    <WtIcon name={tool.icon} size="18" />
                  </span>
                </UiButton>
              );
            })}
          </div>
        ))}
        <InsertTableButton state={table} disabled={editingDisabled} onCommand={onTableCommand} />
      </div>
      ) : null}
      {editorMode === "raw" ? (
        <div
          ref={codeToolbarRef}
          className="document-editor-toolbar__tools"
          role="group"
          aria-label="Source formatting"
        />
      ) : null}
      {editorMode !== "preview" ? (
        <span
          className="document-editor-toolbar__view-divider"
          aria-hidden="true"
        />
      ) : null}
      <WtTabBar
        key={modeRequest}
        id="document-editor-view-tabs"
        className="document-editor-toolbar__modes"
        aria-label="Editor view"
        aria-busy={modeSwitching}
        aria-disabled={modeDisabled}
        list={editorModes}
        activeValue={editorMode}
        tabIndex={modeDisabled ? -1 : 0}
        onWtChange={event => {
          const mode = event.detail?.value;
          if (mode === "rich" || mode === "raw" || mode === "preview") {
            void changeMode(mode);
          }
        }}
        onKeyDown={event => {
          if (modeDisabled) return;
          const index = editorModes.findIndex(mode => mode.value === editorMode);
          let nextIndex: number;
          switch (event.key) {
            case "ArrowRight": nextIndex = (index + 1) % editorModes.length; break;
            case "ArrowLeft": nextIndex = (index + editorModes.length - 1) % editorModes.length; break;
            case "Home": nextIndex = 0; break;
            case "End": nextIndex = editorModes.length - 1; break;
            default: return;
          }
          event.preventDefault();
          void changeMode(editorModes[nextIndex].value);
        }}
      />
    </nav>
  );
}
