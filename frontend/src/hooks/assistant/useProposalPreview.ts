import {
  useCallback,
  useEffect,
  useRef,
  type KeyboardEvent,
  type RefObject,
} from "react";
import type { AiEditNodeReference, AiEditPreview } from "../../editor/index";
import type { AssistantProps } from "../../models/assistant/types";
import type { ChatMessage } from "../../models/assistant/chat-history";
import type { useChatHistory } from "./useChatHistory";
import { createMessage, getRejectedMessage } from "../../models/assistant/assistant-utils";

type ProposalPreviewOptions = Pick<
  AssistantProps,
  "editorRef" | "preview" | "onPreviewChange" | "historyStore"
> & {
  onAccepted: () => void;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  mountedRef: RefObject<boolean>;
  appendMessage: (message: ChatMessage) => void;
  history: ReturnType<typeof useChatHistory>;
};

export function useProposalPreview({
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
}: ProposalPreviewOptions) {
  const { updateMessage, reportOutcome } = history;
  const pendingTurnRef = useRef<{ id: string; proposalId: string } | undefined>(
    undefined
  );
  const previousPreviewIdRef = useRef(preview.preview?.proposalId);
  const resolvingPreviewRef = useRef(false);
  const registerPreview = useCallback(
    (nextPreview: AiEditPreview, turnId: string) => {
      onPreviewChange({ preview: nextPreview, stale: false });
      pendingTurnRef.current = {
        id: turnId,
        proposalId: nextPreview.proposalId,
      };
    },
    [onPreviewChange]
  );
  const recordPreviewOutcome = useCallback(
    async (
      outcome: "accepted" | "rejected" | "obsolete",
      nodeReferences?: AiEditNodeReference[]
    ) => {
      const pending = pendingTurnRef.current;
      if (!pending) return;
      pendingTurnRef.current = undefined;
      updateMessage(`${pending.id}-assistant`, {
        status: outcome,
        ...(nodeReferences ? { metadata: { nodeReferences } } : {}),
      });
      await reportOutcome(
        pending.id,
        outcome === "accepted"
          ? { outcome, proposalId: pending.proposalId, nodeReferences }
          : outcome === "obsolete"
          ? { outcome, proposalId: pending.proposalId, reason: "预览已失效或被清理，未作人工决定。" }
          : { outcome, proposalId: pending.proposalId }
      );
    },
    [reportOutcome, updateMessage]
  );

  useEffect(() => {
    const currentPreviewId = preview.preview?.proposalId;
    if (
      previousPreviewIdRef.current &&
      (!currentPreviewId || preview.stale) &&
      !resolvingPreviewRef.current &&
      pendingTurnRef.current
    ) {
      void recordPreviewOutcome("obsolete");
    }
    previousPreviewIdRef.current = currentPreviewId;
  }, [recordPreviewOutcome, preview.preview?.proposalId, preview.stale]);

  const outcomeOnUnmount = useRef(recordPreviewOutcome);
  useEffect(() => { outcomeOnUnmount.current = recordPreviewOutcome; }, [recordPreviewOutcome]);
  useEffect(() => () => {
    if (!resolvingPreviewRef.current) void outcomeOnUnmount.current("obsolete");
  }, []);

  const handleAccept = useCallback(async () => {
    const editor = editorRef.current;
    if (!editor || busy || preview.stale) {
      return;
    }
    setBusy(true);
    resolvingPreviewRef.current = true;
    try {
      const result = await editor.acceptAiEditPreview();
      if (result.kind === "accepted") {
        await recordPreviewOutcome("accepted", result.nodeReferences);
        if (mountedRef.current) onPreviewChange({ stale: false });
        if (!historyStore)
          appendMessage({
            ...createMessage(
              "assistant",
              "修改已写入编辑器和 SourceDocument。",
              "success"
            ),
            metadata: { nodeReferences: result.nodeReferences },
          });
        if (mountedRef.current) onAccepted();
      } else if (result.kind === "rejected") {
        await recordPreviewOutcome("obsolete");
        if (mountedRef.current) onPreviewChange({ ...preview, stale: true });
        appendMessage(
          createMessage("assistant", getRejectedMessage(result), "error")
        );
      } else {
        appendMessage(
          createMessage("assistant", "当前没有可接受的 AI 预览。", "error")
        );
      }
    } finally {
      resolvingPreviewRef.current = false;
      if (mountedRef.current) setBusy(false);
    }
  }, [
    appendMessage,
    mountedRef,
    recordPreviewOutcome,
    historyStore,
    busy,
    editorRef,
    onAccepted,
    onPreviewChange,
    preview,
    setBusy,
  ]);

  const handleReject = useCallback(async () => {
    const editor = editorRef.current;
    if (!editor || busy) {
      return;
    }
    setBusy(true);
    resolvingPreviewRef.current = true;
    try {
      const result = await editor.rejectAiEditPreview();
      if (result.kind === "discarded") await recordPreviewOutcome(preview.stale ? "obsolete" : "rejected");
      if (mountedRef.current) onPreviewChange({ stale: false });
      if (!historyStore)
        appendMessage(
          createMessage(
            "assistant",
            result.kind === "discarded"
              ? preview.stale ? "已清理失效预览，未作人工拒绝决定。" : "已拒绝这次修改，文档没有变化。"
              : "预览已清理。"
          )
        );
    } finally {
      resolvingPreviewRef.current = false;
      if (mountedRef.current) setBusy(false);
    }
  }, [
    recordPreviewOutcome,
    mountedRef,
    historyStore,
    appendMessage,
    busy,
    editorRef,
    onPreviewChange,
    setBusy,
    preview.stale,
  ]);

  const handleRevealChange = useCallback(
    (operationId: string) => {
      if (preview.stale) {
        return;
      }
      void editorRef.current?.revealAiEditPreviewChange(operationId);
    },
    [editorRef, preview.stale]
  );

  const handleChangeKeyDown = (
    event: KeyboardEvent<HTMLDivElement>,
    operationId: string
  ) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      handleRevealChange(operationId);
    }
  };

  return {
    registerPreview,
    handleAccept,
    handleReject,
    handleRevealChange,
    handleChangeKeyDown,
  };
}
