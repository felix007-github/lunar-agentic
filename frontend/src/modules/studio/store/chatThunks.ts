import { nanoid } from "@reduxjs/toolkit";
import type { AppThunk } from "./index";
import { chatActions, selectDocumentChat, type ChatScope } from "./slices/chatSlice";
import type { ChatHistoryStore, ChatOutcome } from "../components/Assistant/chat/chat-history";

// API clients and AbortSignals stay in thunk closures, never Redux state/actions.
export const loadChatHistory = (scope: ChatScope, api: ChatHistoryStore, signal?: AbortSignal): AppThunk<Promise<void>> =>
  async (dispatch) => {
    const requestId = nanoid();
    dispatch(chatActions.historyRequested({ ...scope, requestId }));
    try {
      const page = await api.load(scope.documentId, { signal });
      signal?.throwIfAborted();
      dispatch(chatActions.historyReceived({ ...scope, requestId, ...page }));
    } catch (error) {
      dispatch(chatActions.historyFailed({ ...scope, requestId, aborted: signal?.aborted,
        error: error instanceof Error ? error.message : "聊天记录加载失败。" }));
    }
  };

export const beginChatTurn = (scope: ChatScope, api: ChatHistoryStore, turnId: string, instruction: string): AppThunk<Promise<string | undefined>> =>
  async (dispatch) => {
    const messages = await api.begin(scope.documentId, turnId, instruction);
    dispatch(chatActions.messagesReceived({ ...scope, messages }));
    return messages.find((message) => message.metadata?.turnId === turnId && message.metadata.runId)?.metadata?.runId;
  };

export const reportChatOutcome = (documentId: string, api: ChatHistoryStore, turnId: string, outcome: ChatOutcome): AppThunk<Promise<void>> =>
  async (dispatch) => {
    const requestId = nanoid();
    const identity = { documentId, turnId, requestId };
    dispatch(chatActions.outcomeRequested({ ...identity, outcome }));
    try {
      const messages = await api.report(documentId, turnId, outcome);
      dispatch(chatActions.outcomeReceived({ ...identity, messages }));
    } catch {
      dispatch(chatActions.outcomeFailed(identity));
    }
  };

export const retryChatOutcomes = (documentId: string, api: ChatHistoryStore): AppThunk<Promise<void>> =>
  async (dispatch, getState) => {
    const pending = selectDocumentChat(getState(), documentId).pendingOutcomes;
    await Promise.all(Object.entries(pending).filter(([, entry]) => entry.status === "failed")
      .map(([turnId, entry]) => dispatch(reportChatOutcome(documentId, api, turnId, entry.outcome))));
  };

export const loadOlderChatMessages = (scope: ChatScope, api: ChatHistoryStore): AppThunk<Promise<void>> =>
  async (dispatch, getState) => {
    const document = selectDocumentChat(getState(), scope.documentId);
    if (document.sessionId !== scope.sessionId || document.olderRequestId || !document.hasMore || document.oldestSequence === undefined) return;
    const requestId = nanoid();
    dispatch(chatActions.olderRequested({ ...scope, requestId }));
    try {
      const page = await api.load(scope.documentId, { before: document.oldestSequence });
      dispatch(chatActions.olderReceived({ ...scope, requestId, ...page }));
    } catch {
      dispatch(chatActions.olderFailed({ ...scope, requestId, error: "更早的聊天记录加载失败，请再次点击加载更早消息。" }));
    }
  };
