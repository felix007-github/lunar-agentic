import type { AssistantSession } from "../../hooks/assistant/useAssistantSession";
import type { AssistantProps } from "../../models/assistant/types";
export function ProposalPreview({
  session,
  preview,
}: {
  session: AssistantSession;
  preview: AssistantProps["preview"];
}) {
  const {
    busy,
    handleAccept,
    handleReject,
    handleRevealChange,
    handleChangeKeyDown,
  } = session;
  const activePreview = preview.preview;
  return (
    <>
      {activePreview ? (
        <section
          className="ai-edit-assistant__preview"
          data-testid="ai-editor-preview"
        >
          <div className="ai-edit-assistant__preview-title">
            <strong>
              待确认修改
              {activePreview.changes.length > 1
                ? `（共 ${activePreview.changes.length} 处）`
                : ""}
            </strong>
            <code>
              v{activePreview.baseVersion.generation}.
              {activePreview.baseVersion.revision}
            </code>
          </div>
          {activePreview.changes.map((change, index) => (
            <div
              className="ai-edit-assistant__change"
              key={change.operationId}
              role="button"
              tabIndex={preview.stale ? -1 : 0}
              aria-disabled={preview.stale}
              aria-label={`定位到第 ${index + 1} 个修改位置 ${
                change.sourceKey
              }`}
              title="点击定位到编辑器中的修改位置"
              data-testid={`ai-editor-change-${change.operationId}`}
              onClick={() => handleRevealChange(change.operationId)}
              onKeyDown={(event) =>
                handleChangeKeyDown(event, change.operationId)
              }
            >
              <span className="ai-edit-assistant__change-label">
                修改位置 {index + 1}
              </span>
              <code>{change.sourceKey}</code>
              <span className="ai-edit-assistant__change-jump">点击定位</span>
            </div>
          ))}
          {preview.stale ? (
            <p
              className="ai-edit-assistant__stale"
              data-testid="ai-editor-preview-stale"
            >
              预览后文档已变化，这个提案已过期。请清理预览后重新发送指令。
            </p>
          ) : null}
          <div className="ai-edit-assistant__preview-actions">
            <button
              data-testid="ai-editor-reject"
              type="button"
              onClick={() => void handleReject()}
              disabled={busy}
            >
              {preview.stale ? "清理失效预览" : "拒绝"}
            </button>
            <button
              className="ai-edit-assistant__accept"
              data-testid="ai-editor-accept"
              type="button"
              onClick={() => void handleAccept()}
              disabled={busy || preview.stale}
            >
              接受修改
            </button>
          </div>
        </section>
      ) : null}
    </>
  );
}
