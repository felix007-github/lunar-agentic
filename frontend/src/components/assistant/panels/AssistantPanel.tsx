import { MessageOutlined, UnorderedListOutlined } from "@ant-design/icons";
import {
  type CSSProperties,
  type ReactNode,
  useId,
  useState,
} from "react";
import "../../../assets/styles/workspace-theme.css";
import "./styles.scss";

export type AssistantPanelView = "chat" | "secondary";

export type AssistantSecondaryPanel = Readonly<{
  content: ReactNode;
  count?: number;
  label: string;
}>;

export type AssistantPanelProps = Readonly<{
  activeView?: AssistantPanelView;
  ariaLabel?: string;
  chat: ReactNode;
  chatLabel?: string;
  className?: string;
  defaultView?: AssistantPanelView;
  headerExtra?: ReactNode;
  onViewChange?: (view: AssistantPanelView) => void;
  secondaryPanel?: AssistantSecondaryPanel;
  style?: CSSProperties;
  title?: ReactNode;
}>;

export function AssistantPanel({
  activeView,
  ariaLabel = "AI assistant",
  chat,
  chatLabel = "Chat",
  className,
  defaultView = "chat",
  headerExtra,
  onViewChange,
  secondaryPanel,
  style,
  title = "Assistant",
}: AssistantPanelProps) {
  const panelId = useId();
  const [internalView, setInternalView] = useState<AssistantPanelView>(
    secondaryPanel ? defaultView : "chat",
  );
  const currentView = secondaryPanel
    ? activeView ?? internalView
    : "chat";
  const chatPanelId = `${panelId}-chat`;
  const secondaryPanelId = `${panelId}-secondary`;

  const selectView = (view: AssistantPanelView) => {
    if (!secondaryPanel && view === "secondary") {
      return;
    }
    if (activeView === undefined) {
      setInternalView(view);
    }
    onViewChange?.(view);
  };

  return (
    <aside
      className={`assistant-panel${className ? ` ${className}` : ""}`}
      aria-label={ariaLabel}
      style={style}
    >
      <header className="workspace-header assistant-panel__header">
        <span className="assistant-panel__identity" aria-hidden="true">
          <svg viewBox="0 0 24 24" focusable="false" aria-hidden="true">
            <path
              d="M12 0 L15 9 L24 12 L15 15 L12 24 L9 15 L0 12 L9 9 Z"
              fill="currentColor"
            />
          </svg>
        </span>
        <span className="assistant-panel__title">
          <strong>{title}</strong>
        </span>

        {secondaryPanel ? (
          <div
            className="assistant-panel__switcher"
            role="tablist"
            aria-label="Assistant panels"
          >
            <button
              type="button"
              role="tab"
              aria-controls={chatPanelId}
              aria-selected={currentView === "chat"}
              className={
                currentView === "chat"
                  ? "assistant-panel__switch--active"
                  : undefined
              }
              onClick={() => selectView("chat")}
            >
              <MessageOutlined aria-hidden="true" />
              <span>{chatLabel}</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-controls={secondaryPanelId}
              aria-selected={currentView === "secondary"}
              className={
                currentView === "secondary"
                  ? "assistant-panel__switch--active"
                  : undefined
              }
              onClick={() => selectView("secondary")}
            >
              <UnorderedListOutlined aria-hidden="true" />
              <span>{secondaryPanel.label}</span>
              {secondaryPanel.count === undefined ? null : (
                <small>{secondaryPanel.count}</small>
              )}
            </button>
          </div>
        ) : headerExtra ? (
          <span className="assistant-panel__header-extra">{headerExtra}</span>
        ) : null}
      </header>

      <div
        className="assistant-panel__panels"
        data-active-panel={currentView}
      >
        <div
          id={chatPanelId}
          className="assistant-panel__panel assistant-panel__panel--chat"
          role="tabpanel"
          aria-hidden={currentView !== "chat"}
        >
          {chat}
        </div>

        {secondaryPanel ? (
          <div
            id={secondaryPanelId}
            className="assistant-panel__panel assistant-panel__panel--secondary"
            role="tabpanel"
            aria-hidden={currentView !== "secondary"}
          >
            {secondaryPanel.content}
          </div>
        ) : null}
      </div>
    </aside>
  );
}
