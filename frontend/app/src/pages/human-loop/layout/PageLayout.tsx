import { PanelResizer } from "@/components/PanelResizer";
import Loading from "@/components/Loading";
import type {
  ComponentProps,
  CSSProperties,
  ReactNode,
  RefObject,
} from "react";
import "./styles.scss";

type PageLayoutProps = Readonly<{
  assistant: ReactNode;
  editor: ReactNode;
  isAssistantResizing: boolean;
  layoutRef: RefObject<HTMLElement | null>;
  layoutStyle: CSSProperties;
  loadError?: string;
  loading?: boolean;
  resizerProps: ComponentProps<typeof PanelResizer>;
  validationStyles?: string;
  workspaceHeader: ReactNode;
}>;

export function PageLayout({
  assistant,
  editor,
  isAssistantResizing,
  layoutRef,
  layoutStyle,
  loadError,
  loading = false,
  resizerProps,
  validationStyles,
  workspaceHeader,
}: PageLayoutProps) {
  return (
    <div className="document-page">
      {validationStyles ? <style>{validationStyles}</style> : null}
      {loadError ? (
        <div className="document-page__load-alert" role="alert">
          <strong>Unable to load HTML</strong>
          <span>{loadError}</span>
        </div>
      ) : null}
      {loading ? (
        <div className="document-page__loading-overlay">
          <Loading size="medium" />
        </div>
      ) : null}
      <main
        ref={layoutRef}
        className={`document-page__split${
          isAssistantResizing ? " document-page__split--resizing" : ""
        }`}
        style={layoutStyle}
      >
        {assistant}
        <PanelResizer {...resizerProps} />
        <div className="document-page__workspace">
          {workspaceHeader}
          <div className="document-page__workspace-content">
            {editor}
          </div>
        </div>
      </main>
    </div>
  );
}
