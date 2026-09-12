import { WtButton, WtIcon } from "@lpcp/components/react";
import type {
  LunarSelectionFormattingState,
  LunarSelectionFormattingTagName,
} from "@lpcp/html-editor/core";
import "./styles.scss";

type EditorToolbarTool = Readonly<{
  icon: string;
  label: string;
  formattingTag?: LunarSelectionFormattingTagName;
}>;

const editorToolGroups: readonly Readonly<{
  label: string;
  tools: readonly EditorToolbarTool[];
}>[] = [
  {
    label: "History",
    tools: [
      { icon: "undo", label: "Undo" },
      { icon: "redo", label: "Redo" },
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

type EditorToolbarProps = Readonly<{
  formatting: LunarSelectionFormattingState;
  onFormat: (tagName: LunarSelectionFormattingTagName) => void;
  onOpenRawPreview: () => void;
}>;

export function EditorToolbar({
  formatting,
  onFormat,
  onOpenRawPreview,
}: EditorToolbarProps) {
  return (
    <nav
      className="document-editor-toolbar"
      aria-label="Editor toolbar"
    >
      <WtButton
        plain
        size="small"
        className="document-editor-toolbar__view"
        aria-label="Open raw editor and preview"
        title="Raw editor and preview"
        onClick={onOpenRawPreview}
      >
        <span
          slot="before"
          className="document-editor-toolbar__view-icon"
          aria-hidden="true"
        >
          <WtIcon name="code" size="18" />
        </span>
      </WtButton>
      <span
        className="document-editor-toolbar__view-divider"
        aria-hidden="true"
      />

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
              const formattingValue = formattingTag
                ? formatting.tags[formattingTag]
                : undefined;
              const formattingDisabled = Boolean(formattingTag) &&
                !formatting.available;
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
                <WtButton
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
                  disabled={formattingDisabled}
                  title={formattingTag
                    ? tool.label
                    : `${tool.label} (coming soon)`}
                  onMouseDown={formattingTag
                    ? event => event.preventDefault()
                    : undefined}
                  onClick={formattingTag && !formattingDisabled
                    ? () => onFormat(formattingTag)
                    : undefined}
                >
                  <span slot="before" aria-hidden="true">
                    <WtIcon name={tool.icon} size="18" />
                  </span>
                </WtButton>
              );
            })}
          </div>
        ))}
      </div>
    </nav>
  );
}
