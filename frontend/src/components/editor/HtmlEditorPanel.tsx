import type { HTMLAttributes } from "react";
import "./HtmlEditorPanel.scss";

export type HtmlEditorPanelBodyProps = HTMLAttributes<HTMLDivElement>;

export function HtmlEditorPanelBody({
  className,
  ...props
}: HtmlEditorPanelBodyProps) {
  return (
    <div
      {...props}
      className={[
        "html-editor-panel__body",
        className ?? "",
      ].filter(Boolean).join(" ")}
    />
  );
}
