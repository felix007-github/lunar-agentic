import {
  forwardRef,
  type HTMLAttributes,
} from "react";
import "./HtmlEditorPanel.scss";

function mergeClassNames(baseClassName: string, className?: string) {
  return className ? `${baseClassName} ${className}` : baseClassName;
}

export const HtmlEditorPanel = forwardRef<
  HTMLElement,
  HTMLAttributes<HTMLElement>
>(function HtmlEditorPanel({ className, ...props }, ref) {
  return (
    <section
      {...props}
      ref={ref}
      className={mergeClassNames("html-editor-panel", className)}
    />
  );
});

export function HtmlEditorPanelHeader({
  className,
  ...props
}: HTMLAttributes<HTMLElement>) {
  return (
    <header
      {...props}
      className={mergeClassNames("html-editor-panel__header", className)}
    />
  );
}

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

export function HtmlEditorPanelEmpty({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      {...props}
      className={mergeClassNames("html-editor-panel__empty", className)}
    />
  );
}
