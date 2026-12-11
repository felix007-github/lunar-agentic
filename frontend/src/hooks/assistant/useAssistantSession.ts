import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
} from "react";
import type { AiEditorContextBudget } from "../../editor/index";
import {
  aiEditTransport,
  aiRetrievalTransport,
  createAiConversationId,
  isAiEditRequestAborted,
  type AiEditStreamEvent,
  type AiEditTransport,
} from "../../services/ai-editor/index";
import { createMessage, formatElapsedTime } from "../../models/assistant/assistant-utils";
import { rememberChatElapsed } from "../../utils/chat-elapsed";
import { useChatHistory } from "./useChatHistory";
import { useChatRequestState } from "./useChatRequestState";
import type { ChatMessage } from "../../models/assistant/chat-history";
import type { AssistantProps } from "../../models/assistant/types";
import { SUMMARY_COMMAND } from "../../services/ai-editor/workflows/options";
import { useProposalPreview } from "./useProposalPreview";
import { runAssistantRequest } from "../../services/ai-editor/workflows/run-assistant-request";

const AI_SELECTION_RELEASE_TIMEOUT_MS = 500;
export function useAssistantSession({
  editorRef,
  editorMode,
  documentId,
  preview,
  onPreviewChange,
  onAccepted = () => undefined,
  transport = aiEditTransport,
  retrievalTransport = aiRetrievalTransport,
  historyStore,
}: AssistantProps) {
  const [instruction, setInstruction] = useState("");
  const [lastContextBudget, setLastContextBudget] =
    useState<AiEditorContextBudget>();
  const [lastCandidateStatus, setLastCandidateStatus] = useState<{
    count: number;
    truncated: boolean;
  }>();
  const [conversationId] = useState(() => createAiConversationId());
  const {
    busy,
    setBusy,
    streamedMessage,
    setStreamedMessage,
    requestPhase,
    setRequestPhase,
    requestProgress,
    setRequestProgress,
    modelProcessingStartedAt,
    setModelProcessingStartedAt,
    modelElapsedSeconds,
    setModelElapsedSeconds,
    setActiveRequestId,
    appendStreamDelta,
    showProgress,
  } = useChatRequestState(documentId, conversationId);
  const activeRequestRef = useRef<
    { requestId: string; controller: AbortController } | undefined
  >(undefined);
  const activeTurnRef = useRef<{ id: string; begun: boolean; runId?: string } | undefined>(
    undefined
  );
  const submittingRef = useRef(false);
  const retrievalIndexKeyRef = useRef<string | undefined>(undefined);
  const mountedRef = useRef(true);
  const history = useChatHistory(documentId, historyStore, conversationId);
  const {
    messages,
    appendMessage: appendHistoryMessage,
    updateMessage,
    beginTurn,
    reportOutcome,
  } = history;
  const historyBlocked =
    history.loading ||
    history.saving ||
    Boolean(history.loadError || history.saveError) ||
    !documentId;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      activeRequestRef.current?.controller.abort();
      activeRequestRef.current = undefined;
      submittingRef.current = false;
    };
  }, []);

  const appendMessage = useCallback(
    (message: ChatMessage) => {
      const turn = activeTurnRef.current;
      if (turn && (message.role === "user" || activeRequestRef.current)) {
        message = {
          ...message,
          id: `${turn.id}-${message.role}`,
          metadata: { ...message.metadata, turnId: turn.id, ...(turn.runId ? { runId: turn.runId } : {}) },
        };
        if (message.role === "user") message.status = "pending";
        else {
          updateMessage(`${turn.id}-user`, { status: "complete" });
          if (
            turn.begun &&
            (message.status === "error" || message.status === "stopped")
          ) {
            void reportOutcome(
              turn.id,
              message.status === "stopped"
                ? { outcome: "stopped" }
                : { outcome: "error", message: message.text.slice(0, 10_000) }
            );
          }
        }
      }
      appendHistoryMessage(message);
    },
    [appendHistoryMessage, updateMessage, reportOutcome]
  );

  useEffect(() => {
    if (!busy || modelProcessingStartedAt === undefined) return;
    const updateElapsedTime = () => {
      setModelElapsedSeconds(
        Math.floor((Date.now() - modelProcessingStartedAt) / 1_000)
      );
    };
    updateElapsedTime();
    const timer = window.setInterval(updateElapsedTime, 1_000);
    return () => window.clearInterval(timer);
  }, [busy, modelProcessingStartedAt, setModelElapsedSeconds]);

  const previewActions = useProposalPreview({
    editorRef,
    preview,
    onPreviewChange,
    onAccepted,
    historyStore,
    busy,
    setBusy,
    mountedRef,
    appendMessage,
    history,
  });
  const { registerPreview } = previewActions;

  const holdCurrentSelection = useCallback(() => {
    void editorRef.current?.holdAiSelection();
  }, [editorRef]);

  const handleSubmit = useCallback(
    async (event?: FormEvent, requestedCommand?: string) => {
      event?.preventDefault();
      const command = requestedCommand?.trim() || instruction.trim();
      if (!command || busy || submittingRef.current || historyBlocked) {
        return;
      }

      if (preview.preview) {
        return;
      }

      const turnId = createAiConversationId();
      activeTurnRef.current = { id: turnId, begun: false };
      appendMessage(createMessage("user", command));
      if (editorMode !== "rich") {
        appendMessage(
          createMessage(
            "assistant",
            "AI 编辑只读取已同步的 Rich 状态，请先切换到 Rich Text Editor。",
            "error"
          )
        );
        return;
      }

      const editor = editorRef.current;
      if (!editor) {
        appendMessage(
          createMessage("assistant", "编辑器尚未就绪，请稍后重试。", "error")
        );
        return;
      }

      submittingRef.current = true;
      setBusy(true);
      setStreamedMessage("");
      setRequestPhase(command === SUMMARY_COMMAND ? "document" : "reply");
      setModelProcessingStartedAt(undefined);
      setModelElapsedSeconds(0);
      setRequestProgress([
        {
          id: "read-context",
          label: "正在读取编辑器上下文",
          detail: "确认当前选区与 SourceDocument 版本",
        },
      ]);
      let modelStartedAt: number | undefined;
      const startModelProcessing = () => {
        if (modelStartedAt !== undefined) return;
        modelStartedAt = Date.now();
        setModelProcessingStartedAt(modelStartedAt);
      };
      const withModelElapsedTime = (message: string) => {
        if (modelStartedAt === undefined) return message;
        const elapsedSeconds = (Date.now() - modelStartedAt) / 1_000;
        rememberChatElapsed(turnId, elapsedSeconds);
        return `${message}\n\n（AI 处理耗时 ${formatElapsedTime(elapsedSeconds)}）`;
      };
      const controller = new AbortController();
      const contextOperationId = `context-${Date.now()}-${Math.random()}`;
      activeRequestRef.current?.controller.abort();
      activeRequestRef.current = {
        requestId: contextOperationId,
        controller,
      };
      setActiveRequestId(contextOperationId);
      const onStreamEvent = (streamEvent: AiEditStreamEvent) => {
        if (
          !mountedRef.current ||
          controller.signal.aborted ||
          activeRequestRef.current?.controller !== controller ||
          activeRequestRef.current.requestId !== streamEvent.requestId
        )
          return;
        if (streamEvent.type === "message-delta") {
          appendStreamDelta(streamEvent.requestId, streamEvent.delta);
        } else {
          showProgress({
            id: "server-response",
            label: streamEvent.message,
          });
        }
      };
      try {
        const bindRun = (runId: string) => {
          const turn = activeTurnRef.current;
          if (turn?.id !== turnId) return;
          // Standalone model requests each have a run ID. Persisted turns share one.
          if (historyStore && turn.runId && turn.runId !== runId) {
            controller.abort();
            throw new Error("执行记录与当前对话轮次不一致，未应用修改。");
          }
          turn.runId = runId;
          updateMessage(`${turnId}-user`, { metadata: { turnId, runId } });
          updateMessage(`${turnId}-assistant`, { metadata: { turnId, runId } });
        };
        const runId = await beginTurn(turnId, command);
        if (runId) bindRun(runId);
        if (activeTurnRef.current?.id === turnId)
          activeTurnRef.current.begun = true;
        controller.signal.throwIfAborted();
        const runTransport: AiEditTransport = {
          label: transport.label,
          send: (request, options) => transport.send(request, { ...options, onRun: bindRun }),
        };
        await runAssistantRequest({
          editor,
          command,
          conversationId,
          documentId,
          turnId: historyStore ? turnId : undefined,
          controller,
          transport: runTransport,
          retrievalTransport,
          retrievalIndexKeyRef,
          activateRequest(requestId) {
            activeRequestRef.current = { requestId, controller };
            setActiveRequestId(requestId);
          },
          isRequestCurrent: (requestId) =>
            activeRequestRef.current?.requestId === requestId,
          isActive: () => activeRequestRef.current?.controller === controller,
          isMounted: () => mountedRef.current,
          onStreamEvent,
          showProgress,
          startModelProcessing,
          withModelElapsedTime,
          clearStream: () => setStreamedMessage(""),
          clearInstruction: () => setInstruction(""),
          setRequestPhase,
          appendMessage,
          updateContext(snapshot, includeEmptyCandidates = false) {
            setLastContextBudget(snapshot.context.budget);
            setLastCandidateStatus(
              snapshot.context.editCandidates || includeEmptyCandidates
                ? {
                    count: snapshot.context.editCandidates?.length ?? 0,
                    truncated:
                      snapshot.context.editCandidatesTruncated ?? false,
                  }
                : undefined
            );
          },
          updateBudget: setLastContextBudget,
          onPreviewChange(nextPreview) {
            registerPreview(nextPreview, turnId);
          },
        });
      } catch (error) {
        if (
          mountedRef.current &&
          activeRequestRef.current?.controller === controller
        ) {
          setStreamedMessage("");
        }
        if (isAiEditRequestAborted(error)) {
          if (
            mountedRef.current &&
            activeRequestRef.current?.controller === controller
          ) {
            appendMessage(
              createMessage(
                "assistant",
                "已停止生成，文档没有变化。",
                undefined,
                { status: "stopped" }
              )
            );
          }
          return;
        }
        appendMessage(
          createMessage(
            "assistant",
            withModelElapsedTime(
              error instanceof Error ? error.message : "创建 AI 预览失败。"
            ),
            "error"
          )
        );
      } finally {
        if (
          mountedRef.current &&
          activeRequestRef.current?.controller === controller
        ) {
          setRequestPhase(undefined);
        }
        try {
          await Promise.race([
            editor.releaseAiSelection().catch(() => false),
            new Promise<boolean>((resolve) => {
              window.setTimeout(
                () => resolve(false),
                AI_SELECTION_RELEASE_TIMEOUT_MS
              );
            }),
          ]);
        } finally {
          if (
            !activeRequestRef.current ||
            activeRequestRef.current.controller === controller
          ) {
            activeRequestRef.current = undefined;
            submittingRef.current = false;
            if (mountedRef.current) {
              setActiveRequestId(undefined);
              setBusy(false);
              setRequestProgress([]);
              setStreamedMessage("");
            }
          }
        }
      }
    },
    [
      appendMessage,
      appendStreamDelta,
      beginTurn,
      busy,
      conversationId,
      documentId,
      editorMode,
      editorRef,
      instruction,
      historyBlocked,
      historyStore,
      registerPreview,
      preview.preview,
      retrievalTransport,
      setActiveRequestId,
      setBusy,
      setModelElapsedSeconds,
      setModelProcessingStartedAt,
      setRequestPhase,
      setRequestProgress,
      setStreamedMessage,
      showProgress,
      transport,
      updateMessage,
    ]
  );

  return {
    instruction,
    setInstruction,
    lastContextBudget,
    lastCandidateStatus,
    history,
    messages,
    busy,
    streamedMessage,
    requestPhase,
    requestProgress,
    modelProcessingStartedAt,
    modelElapsedSeconds,
    holdCurrentSelection,
    handleSubmit,
    historyBlocked,
    ...previewActions,
    stopRequest: () => activeRequestRef.current?.controller.abort(),
  };
}
export type AssistantSession = ReturnType<typeof useAssistantSession>;
