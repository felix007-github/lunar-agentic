import type { HTMLAttributes } from "react";
import "./HtmlEditorPanel.scss";

export type HtmlEditorPanelBodyProps = HTMLAttributes<HTMLDivElement> & {
  withHeatBar?: boolean;
};

export function HtmlEditorPanelBody({
  className,
  withHeatBar = false,
  ...props
}: HtmlEditorPanelBodyProps) {
  return (
    <div
      {...props}
      className={[
        "html-editor-panel__body",
        withHeatBar ? "html-editor-panel__body--with-heat-bar" : "",
        className ?? "",
      ].filter(Boolean).join(" ")}
    />
  );
}
