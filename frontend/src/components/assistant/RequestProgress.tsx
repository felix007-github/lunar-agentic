import type { AssistantSession } from "../../hooks/assistant/useAssistantSession";
import { formatElapsedTime } from "../../models/assistant/assistant-utils";
export function RequestProgress({ session }: { session: AssistantSession }) {
  const {
    requestPhase,
    streamedMessage,
    requestProgress,
    modelProcessingStartedAt,
    modelElapsedSeconds,
  } = session;
  const activeProgress = requestProgress.at(-1);
  return (
    <>
      {requestPhase === "document" &&
      !streamedMessage &&
      requestProgress.length > 0 ? (
        <section
          className="ai-edit-assistant__progress"
          data-testid="ai-editor-progress"
          aria-label="AI 请求处理进度"
        >
          <div className="ai-edit-assistant__progress-heading" role="status">
            <span className="ai-edit-assistant__progress-spinner" />
            <strong>AI 正在处理</strong>
            {modelProcessingStartedAt !== undefined ? (
              <time className="ai-edit-assistant__progress-elapsed">
                AI 处理 {formatElapsedTime(modelElapsedSeconds)}
              </time>
            ) : null}
          </div>
          {activeProgress?.totalItems ? (
            <div className="ai-edit-assistant__progress-meter">
              <progress
                aria-label="文档分块摘要进度"
                max={activeProgress.totalItems}
                value={activeProgress.completedItems || 0}
              />
              <span>
                {activeProgress.completedItems || 0}/{activeProgress.totalItems}
              </span>
            </div>
          ) : null}
          <ol>
            {requestProgress.map((step, index) => {
              const active = index === requestProgress.length - 1;
              return (
                <li
                  className={
                    active
                      ? "ai-edit-assistant__progress-step ai-edit-assistant__progress-step--active"
                      : "ai-edit-assistant__progress-step ai-edit-assistant__progress-step--complete"
                  }
                  data-testid={`ai-editor-progress-${step.id}`}
                  key={step.id}
                >
                  <span className="ai-edit-assistant__progress-marker">
                    {active ? "" : "✓"}
                  </span>
                  <span>
                    {step.label}
                    {step.detail ? <small>{step.detail}</small> : null}
                  </span>
                </li>
              );
            })}
          </ol>
          <p>
            AI
            计时包含请求排队、网络传输和模型处理等待；不展示模型内部推理内容。
          </p>
        </section>
      ) : null}
    </>
  );
}
