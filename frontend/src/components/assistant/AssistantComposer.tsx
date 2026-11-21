import { useId, useState, type KeyboardEvent } from "react";
import { Popover } from "antd";
import {
  LoadingOutlined,
  PlusOutlined,
  RobotOutlined,
  SendOutlined,
  StopOutlined,
} from "@ant-design/icons";
import type { AssistantSession } from "../../hooks/assistant/useAssistantSession";
import type { AssistantProps } from "../../models/assistant/types";
import { formatCharacterCount } from "../../models/assistant/assistant-utils";
import { SUMMARY_COMMAND } from "../../services/ai-editor/workflows/options";
export function AssistantComposer({
  session,
  preview,
  chatContext,
  tools = [],
}: Pick<AssistantProps, "preview" | "chatContext" | "tools"> & {
  session: AssistantSession;
}) {
  const {
    instruction,
    setInstruction,
    history,
    busy,
    requestPhase,
    lastContextBudget,
    lastCandidateStatus,
    handleSubmit,
    holdCurrentSelection,
    stopRequest,
    historyBlocked,
  } = session;
  const activePreview = preview.preview;
  const canStop = busy && requestPhase !== undefined;
  const [toolsOpen, setToolsOpen] = useState(false);
  const toolsId = useId();
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void handleSubmit();
    }
  };
  return (
    <form className="ai-edit-assistant__composer" onSubmit={handleSubmit}>
      {history.saveError ? (
        <div className="ai-edit-assistant__history-notice" role="alert">
          {history.saveError}{" "}
          <button type="button" onClick={history.retrySave}>
            重试同步
          </button>
        </div>
      ) : null}
      {lastContextBudget || lastCandidateStatus ? (
        <div className="ai-edit-assistant__context-controls">
          {lastContextBudget ? (
            <span
              className={
                lastContextBudget.truncated
                  ? "ai-edit-assistant__context-budget ai-edit-assistant__context-budget--truncated"
                  : "ai-edit-assistant__context-budget"
              }
              title="不包含必须保持精确的选中文本"
            >
              上下文{" "}
              {formatCharacterCount(lastContextBudget.usedContentCharacters)}/
              {formatCharacterCount(lastContextBudget.maxContentCharacters)}
              {lastContextBudget.truncated ? " · 已裁剪" : ""}
            </span>
          ) : null}
          {lastCandidateStatus ? (
            <span
              className={
                lastCandidateStatus.truncated
                  ? "ai-edit-assistant__context-budget ai-edit-assistant__context-budget--truncated"
                  : "ai-edit-assistant__context-budget"
              }
            >
              全文候选 {lastCandidateStatus.count}
              {lastCandidateStatus.truncated ? " · 已裁剪" : ""}
            </span>
          ) : null}
        </div>
      ) : null}
      <div className="ai-edit-assistant__input-shell">
        {chatContext ? (
          <div className="ai-edit-assistant__input-context">{chatContext}</div>
        ) : null}
        <textarea
          data-testid="ai-editor-instruction"
          value={instruction}
          onChange={(event) => setInstruction(event.target.value)}
          onKeyDown={handleKeyDown}
          onFocus={holdCurrentSelection}
          placeholder="Ask a question..."
          rows={3}
          disabled={busy || Boolean(activePreview) || historyBlocked}
        />
        <div className="ai-edit-assistant__composer-actions">
          <Popover
            arrow={false}
            classNames={{ root: "ai-edit-assistant__tools-popover" }}
            content={
              <div
                id={toolsId}
                className="ai-edit-assistant__tools"
                role="menu"
                aria-label="Assistant tools"
              >
                <button
                  type="button"
                  role="menuitem"
                  data-testid="ai-editor-generate-summary"
                  onClick={() => {
                    setToolsOpen(false);
                    void handleSubmit(undefined, SUMMARY_COMMAND);
                  }}
                  disabled={busy || Boolean(activePreview) || historyBlocked}
                >
                  <RobotOutlined />
                  <span>
                    <strong>Document summary</strong>
                    <small>Generate or update the full-document summary.</small>
                  </span>
                </button>
                {tools.map((tool) => (
                  <button
                    type="button"
                    role="menuitem"
                    key={tool.key}
                    disabled={
                      busy ||
                      Boolean(activePreview) ||
                      historyBlocked ||
                      tool.disabled
                    }
                    onClick={() => {
                      setToolsOpen(false);
                      void tool.onSelect();
                    }}
                  >
                    {tool.icon}
                    <span>
                      <strong>{tool.label}</strong>
                      {tool.description ? (
                        <small>{tool.description}</small>
                      ) : null}
                    </span>
                  </button>
                ))}
              </div>
            }
            destroyOnHidden
            open={toolsOpen}
            placement="topLeft"
            trigger="click"
            onOpenChange={setToolsOpen}
          >
            <button
              type="button"
              className="ai-edit-assistant__quick-action"
              aria-label="Open assistant tools"
              aria-controls={toolsId}
              aria-expanded={toolsOpen}
            >
              <PlusOutlined />
            </button>
          </Popover>
          <button
            className="ai-edit-assistant__send"
            type={busy ? "button" : "submit"}
            aria-label={
              canStop ? "Stop generating" : busy ? "Generating preview" : "Send"
            }
            title={canStop ? "停止生成" : "发送（Enter）"}
            onClick={
              busy
                ? (event) => {
                    // Aborting may restore type="submit" before the browser's
                    // default click action. Do not accidentally submit again.
                    event.preventDefault();
                    stopRequest();
                  }
                : undefined
            }
            disabled={
              busy
                ? !canStop
                : Boolean(activePreview) ||
                  historyBlocked ||
                  !instruction.trim()
            }
          >
            {canStop ? (
              <StopOutlined />
            ) : busy ? (
              <LoadingOutlined spin />
            ) : (
              <SendOutlined />
            )}
          </button>
        </div>
      </div>
    </form>
  );
}
