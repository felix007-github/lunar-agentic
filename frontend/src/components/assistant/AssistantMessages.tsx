import { useEffect, useRef } from "react";
import type { AssistantSession } from "../../hooks/assistant/useAssistantSession";
import type { AssistantProps } from "../../models/assistant/types";
import { MathLiveContent } from "../markdown/MathLiveContent";
import { MarkdownMessage } from "../markdown/MarkdownMessage";
import { MessageNodeLinks } from "./MessageNodeLinks";
import { RequestProgress } from "./RequestProgress";
import { ProposalPreview } from "./ProposalPreview";
import { studioRunUrl } from "../../models/assistant/chat-run";
export function AssistantMessages({
  session,
  editorRef,
  editorMode,
  preview,
}: Pick<AssistantProps, "editorRef" | "editorMode" | "preview"> & {
  session: AssistantSession;
}) {
  const { history, messages, busy, requestPhase, streamedMessage } = session;
  const activePreview = preview.preview;
  const showReply =
    requestPhase !== undefined &&
    (requestPhase === "reply" || Boolean(streamedMessage));
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const lastMessageId = messages.at(-1)?.id;
  const { requestProgress } = session;
  const runLinks = new Map<string, string>();
  for (const message of messages) {
    const runId = message.metadata?.runId;
    if (runId && !runLinks.has(runId)) runLinks.set(runId, message.id);
  }
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ block: "nearest" });
  }, [
    lastMessageId,
    preview.preview?.proposalId,
    requestProgress,
    requestPhase,
    streamedMessage,
  ]);
  return (
    <div className="ai-edit-assistant__messages" aria-live="polite">
      {history.loading ? (
        <p className="ai-edit-assistant__history-notice" role="status">
          正在加载聊天记录…
        </p>
      ) : null}
      {history.loadError ? (
        <div className="ai-edit-assistant__history-notice" role="alert">
          {history.loadError}{" "}
          <button type="button" onClick={history.retryLoad}>
            重新加载
          </button>
        </div>
      ) : null}
      {history.hasMore ? (
        <button
          type="button"
          className="ai-edit-assistant__history-more"
          onClick={() => void history.loadOlder()}
          disabled={history.loadingOlder}
        >
          {history.loadingOlder ? "正在加载…" : "加载更早消息"}
        </button>
      ) : null}
      {history.olderError ? (
        <p className="ai-edit-assistant__history-notice" role="alert">
          {history.olderError}
        </p>
      ) : null}
      {messages.map((message) => (
        <div
          className={`ai-edit-assistant__message ai-edit-assistant__message--${
            message.role
          }${
            message.tone ? ` ai-edit-assistant__message--${message.tone}` : ""
          }`}
          key={message.id}
        >
          {message.role === "assistant" ? (
            <MarkdownMessage text={message.text} />
          ) : (
            <MathLiveContent text={message.text} />
          )}
          {message.status === "accepted" ||
          message.status === "rejected" ||
          message.status === "obsolete" ||
          message.status === "stopped" ||
          (message.status === "pending" &&
            !busy &&
            !(
              activePreview &&
              message.metadata?.proposalId === activePreview.proposalId
            )) ? (
            <small className="ai-edit-assistant__message-status">
              {message.status === "accepted"
                ? "已接受到编辑器"
                : message.status === "rejected"
                ? "已拒绝"
                : message.status === "obsolete"
                ? "预览已失效，未作人工决定"
                : message.status === "stopped"
                ? "已停止"
                : message.role === "user"
                ? "上次回复未完成，可重新发送"
                : "历史提案未确认，请重新发起修改"}
            </small>
          ) : null}
          {message.metadata?.runId && runLinks.get(message.metadata.runId) === message.id ? (
            <a className="ai-edit-assistant__run-link" href={studioRunUrl(message.metadata.runId)}
              target="_blank" rel="noreferrer" data-studio-run-id={message.metadata.runId}>
              查看执行详情 ↗
            </a>
          ) : null}
          {message.role === "assistant" &&
          message.metadata?.nodeReferences?.length ? (
            <MessageNodeLinks
              references={message.metadata.nodeReferences}
              disabled={editorMode !== "rich"}
              onReveal={async (reference) =>
                (await editorRef.current?.revealAiEditNode(reference)) || false
              }
            />
          ) : null}
        </div>
      ))}

      {showReply ? (
        <div
          className="ai-edit-assistant__message ai-edit-assistant__message--assistant"
          data-testid={
            streamedMessage
              ? "ai-editor-streaming-message"
              : "ai-editor-reply-pending"
          }
          aria-label={streamedMessage ? "正在接收 AI 回复" : "正在等待 AI 回复"}
          aria-busy="true"
        >
          {streamedMessage ? (
            <MarkdownMessage text={streamedMessage} streaming />
          ) : (
            <span className="ai-edit-assistant__reply-pending" role="status">
              <span
                className="ai-edit-assistant__progress-spinner"
                aria-hidden="true"
              />
              正在回复…
            </span>
          )}
        </div>
      ) : null}

      <RequestProgress session={session} />
      <ProposalPreview session={session} preview={preview} />
      <div ref={messagesEndRef} aria-hidden="true" />
    </div>
  );
}
