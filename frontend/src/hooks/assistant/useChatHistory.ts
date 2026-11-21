import { useCallback, useEffect, useMemo, useRef } from "react";
import { useAppDispatch, useAppSelector } from "../useStore";
import { beginChatTurn, loadChatHistory, loadOlderChatMessages, reportChatOutcome, retryChatOutcomes } from "../../store/thunks/chat-thunks";
import { chatActions, selectChatSyncError, selectDocumentChat } from "../../store/slices/chat-slice";
import type { ChatHistoryStore, ChatMessage, ChatOutcome } from "../../models/assistant/chat-history";

export function useChatHistory(documentId: string, api: ChatHistoryStore | undefined, sessionId: string) {
  const dispatch = useAppDispatch();
  const document = useAppSelector((state) => selectDocumentChat(state, documentId));
  const saveError = useAppSelector((state) => selectChatSyncError(state, documentId));
  const scope = useMemo(() => ({ documentId, sessionId }), [documentId, sessionId]);
  const loadController = useRef<AbortController | undefined>(undefined);

  const retryLoad = useCallback(() => {
    if (!api || !documentId) return;
    loadController.current?.abort();
    const controller = new AbortController();
    loadController.current = controller;
    void dispatch(loadChatHistory(scope, api, controller.signal));
  }, [api, dispatch, documentId, scope]);

  useEffect(() => {
    dispatch(chatActions.sessionOpened(scope));
    retryLoad();
    return () => {
      loadController.current?.abort();
      dispatch(chatActions.sessionClosed(scope));
    };
  }, [dispatch, scope, retryLoad]);

  const appendMessage = useCallback((message: ChatMessage) => {
    dispatch(chatActions.messagesReceived({ ...scope, messages: [message] }));
  }, [dispatch, scope]);
  const updateMessage = useCallback((id: string | undefined, patch: Partial<ChatMessage>) => {
    if (id) dispatch(chatActions.messageUpdated({ ...scope, id, patch }));
  }, [dispatch, scope]);
  const beginTurn = useCallback(async (turnId: string, instruction: string) => {
    if (api) return await dispatch(beginChatTurn(scope, api, turnId, instruction));
  }, [api, dispatch, scope]);
  const reportOutcome = useCallback(async (turnId: string, outcome: ChatOutcome) => {
    if (api) await dispatch(reportChatOutcome(documentId, api, turnId, outcome));
  }, [api, dispatch, documentId]);
  const retrySave = useCallback(() => {
    if (api) void dispatch(retryChatOutcomes(documentId, api));
  }, [api, dispatch, documentId]);
  const loadOlder = useCallback(async () => {
    if (api) await dispatch(loadOlderChatMessages(scope, api));
  }, [api, dispatch, scope]);

  return {
    messages: document.messages, appendMessage, updateMessage, beginTurn, reportOutcome,
    loading: Boolean(api && documentId && (document.sessionId !== sessionId ||
      document.historyStatus === "idle" || document.historyStatus === "loading")),
    loadError: document.loadError, saveError, saving: Object.keys(document.pendingOutcomes).length > 0, olderError: document.olderError,
    hasMore: document.hasMore, loadingOlder: Boolean(document.olderRequestId),
    loadOlder, retryLoad, retrySave,
  };
}
