import { PanelResizer } from "@/components/common/panel-resizer";
import PageLoading from "@/components/common/loading/PageLoading";
import { ConfigProvider } from "antd";
import { workspaceSurfaceTheme } from "../assets/styles/workspace-theme";
import type {
  ComponentProps,
  CSSProperties,
  ReactNode,
  RefObject,
} from "react";
import "./EditorWorkspaceLayout.scss";

type EditorWorkspaceLayoutProps = Readonly<{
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
  workspaceNotice?: ReactNode;
}>;

export function EditorWorkspaceLayout({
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
  workspaceNotice,
}: EditorWorkspaceLayoutProps) {
  return (
    <ConfigProvider theme={workspaceSurfaceTheme}>
    <div className="document-page">
      {validationStyles ? <style>{validationStyles}</style> : null}
      {loadError ? (
        <div className="document-page__load-alert" role="alert">
          <strong>Unable to load HTML</strong>
          <span>{loadError}</span>
        </div>
      ) : null}
      {loading ? <PageLoading /> : null}
      {workspaceNotice}
      <main
        ref={layoutRef}
        className={`document-page__split${
          isAssistantResizing ? " document-page__split--resizing" : ""
        }`}
        style={layoutStyle}
      >
        <div className="document-page__workspace">
          {workspaceHeader}
          <div className="document-page__workspace-content">
            {editor}
          </div>
        </div>
        <PanelResizer {...resizerProps} />
        {assistant}
      </main>
    </div>
    </ConfigProvider>
  );
}
