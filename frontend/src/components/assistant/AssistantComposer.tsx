import type { KeyboardEvent } from "react";
import {
  LoadingOutlined,
  RobotOutlined,
  SendOutlined,
  StopOutlined,
} from "@ant-design/icons";
import type { AssistantSession } from "../../hooks/assistant/useAssistantSession";
import type { AssistantProps } from "../../models/assistant/types";
import { formatCharacterCount } from "../../models/assistant/assistant-utils";
import { SUMMARY_COMMAND } from "../../services/ai-editor/workflows/options";
import { ComposerToolsMenu } from "./ComposerToolsMenu";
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
  const toolsDisabled = busy || Boolean(activePreview) || historyBlocked;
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
          <ComposerToolsMenu
            label="Open assistant tools"
            items={[
              {
                key: "document-summary",
                testId: "ai-editor-generate-summary",
                label: "Document summary",
                description: "Generate or update the full-document summary.",
                icon: <RobotOutlined />,
                disabled: toolsDisabled,
                onSelect: () => { void handleSubmit(undefined, SUMMARY_COMMAND); },
              },
              ...tools.map(tool => ({ ...tool, disabled: toolsDisabled || tool.disabled })),
            ]}
          />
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
