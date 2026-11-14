import { createSlice, type PayloadAction } from "@reduxjs/toolkit";
import type { ChatHistoryPage, ChatMessage, ChatOutcome } from "../../components/Assistant/chat/chat-history";
import { advanceAiRequestProgress, type AiRequestProgressStep } from "../../components/Assistant/chat/ai-request-progress";

export type ChatRequestState = {
  busy: boolean;
  requestId?: string;
  text: string;
  phase?: "reply" | "document";
  progress: AiRequestProgressStep[];
  modelStartedAt?: number;
  elapsedSeconds: number;
};
type OutcomeSync = { outcome: ChatOutcome; requestId: string; status: "pending" | "failed" };
export type DocumentChatState = {
  sessionId?: string;
  messages: ChatMessage[];
  historyStatus: "idle" | "loading" | "loaded" | "error";
  historyRequestId?: string;
  historyChangedIds: string[];
  loadError: string;
  hasMore: boolean;
  oldestSequence?: number;
  olderRequestId?: string;
  olderError: string;
  pendingOutcomes: Record<string, OutcomeSync>;
  request: ChatRequestState;
};
export type ChatState = { documents: Record<string, DocumentChatState> };
export type ChatScope = { documentId: string; sessionId: string };
type HistoryScope = ChatScope & { requestId: string };

const emptyRequest = (): ChatRequestState => ({ busy: false, text: "", progress: [], elapsedSeconds: 0 });
const emptyDocument = (): DocumentChatState => ({
  messages: [], historyStatus: "idle", historyChangedIds: [], loadError: "", hasMore: false,
  olderError: "", pendingOutcomes: {}, request: emptyRequest(),
});
const initialState: ChatState = { documents: {} };
const EMPTY_DOCUMENT = emptyDocument();

function currentDocument(state: ChatState, scope: ChatScope) {
  const document = state.documents[scope.documentId];
  return document?.sessionId === scope.sessionId ? document : undefined;
}
function upsertMessages(document: DocumentChatState, incoming: ChatMessage[]) {
  const positions = new Map(document.messages.map((message, index) => [message.id, index]));
  for (const message of incoming) {
    const index = positions.get(message.id);
    if (index === undefined) {
      positions.set(message.id, document.messages.length);
      document.messages.push(message);
    } else {
      document.messages[index] = { ...document.messages[index], ...message };
    }
    if (document.historyStatus === "loading" && !document.historyChangedIds.includes(message.id)) {
      document.historyChangedIds.push(message.id);
    }
  }
}

const chatSlice = createSlice({
  name: "chat",
  initialState,
  reducers: {
    sessionOpened(state, { payload }: PayloadAction<ChatScope>) {
      const document = state.documents[payload.documentId] ??= emptyDocument();
      document.sessionId = payload.sessionId;
      document.request = emptyRequest();
      document.historyStatus = "idle";
      document.historyRequestId = undefined;
      document.olderRequestId = undefined;
      document.loadError = "";
      document.olderError = "";
    },
    sessionClosed(state, { payload }: PayloadAction<ChatScope>) {
      const document = currentDocument(state, payload);
      if (!document) return;
      document.sessionId = undefined;
      document.request = emptyRequest();
      document.historyRequestId = undefined;
      document.olderRequestId = undefined;
      if (document.historyStatus === "loading") document.historyStatus = "idle";
    },
    historyRequested(state, { payload }: PayloadAction<HistoryScope>) {
      const document = currentDocument(state, payload);
      if (!document) return;
      document.historyStatus = "loading";
      document.historyRequestId = payload.requestId;
      document.historyChangedIds = [];
      document.loadError = "";
    },
    historyReceived(state, { payload }: PayloadAction<HistoryScope & ChatHistoryPage>) {
      const document = currentDocument(state, payload);
      if (!document || document.historyRequestId !== payload.requestId) return;
      // A response captured before a status sync must not roll the UI back.
      const changed = new Set(document.historyChangedIds);
      for (const message of document.messages) {
        if (message.metadata?.turnId && document.pendingOutcomes[message.metadata.turnId]) changed.add(message.id);
      }
      const local = new Map(document.messages.map((message) => [message.id, message]));
      const receivedIds = new Set(payload.messages.map((message) => message.id));
      document.messages = [
        ...payload.messages.map((message) => changed.has(message.id) ? local.get(message.id) ?? message : message),
        ...document.messages.filter((message) => changed.has(message.id) && !receivedIds.has(message.id)),
      ];
      document.historyStatus = "loaded";
      document.historyRequestId = undefined;
      document.historyChangedIds = [];
      document.hasMore = payload.hasMore;
      document.oldestSequence = payload.messages[0]?.sequence;
    },
    historyFailed(state, { payload }: PayloadAction<HistoryScope & { error: string; aborted?: boolean }>) {
      const document = currentDocument(state, payload);
      if (!document || document.historyRequestId !== payload.requestId) return;
      document.historyStatus = payload.aborted ? "idle" : "error";
      document.historyRequestId = undefined;
      document.loadError = payload.aborted ? "" : payload.error;
    },
    messagesReceived(state, { payload }: PayloadAction<ChatScope & { messages: ChatMessage[] }>) {
      const document = currentDocument(state, payload);
      if (document) upsertMessages(document, payload.messages);
    },
    messageUpdated(state, { payload }: PayloadAction<ChatScope & { id: string; patch: Partial<ChatMessage> }>) {
      const document = currentDocument(state, payload);
      const previous = document?.messages.find((message) => message.id === payload.id);
      if (document && previous) upsertMessages(document, [{ ...previous, ...payload.patch,
        metadata: { ...previous.metadata, ...payload.patch.metadata } }]);
    },
    olderRequested(state, { payload }: PayloadAction<HistoryScope>) {
      const document = currentDocument(state, payload);
      if (!document) return;
      document.olderRequestId = payload.requestId;
      document.olderError = "";
    },
    olderReceived(state, { payload }: PayloadAction<HistoryScope & ChatHistoryPage>) {
      const document = currentDocument(state, payload);
      if (!document || document.olderRequestId !== payload.requestId) return;
      const existing = new Set(document.messages.map((message) => message.id));
      document.messages = [...payload.messages.filter((message) => !existing.has(message.id)), ...document.messages];
      document.hasMore = payload.hasMore;
      document.oldestSequence = payload.messages[0]?.sequence;
      document.olderRequestId = undefined;
    },
    olderFailed(state, { payload }: PayloadAction<HistoryScope & { error: string }>) {
      const document = currentDocument(state, payload);
      if (!document || document.olderRequestId !== payload.requestId) return;
      document.olderRequestId = undefined;
      document.olderError = payload.error;
    },
    outcomeRequested(state, { payload }: PayloadAction<{ documentId: string; turnId: string; requestId: string; outcome: ChatOutcome }>) {
      const document = state.documents[payload.documentId];
      if (document) document.pendingOutcomes[payload.turnId] = {
        outcome: payload.outcome, requestId: payload.requestId, status: "pending",
      };
    },
    outcomeReceived(state, { payload }: PayloadAction<{ documentId: string; turnId: string; requestId: string; messages: ChatMessage[] }>) {
      const document = state.documents[payload.documentId];
      if (document?.pendingOutcomes[payload.turnId]?.requestId !== payload.requestId) return;
      delete document.pendingOutcomes[payload.turnId];
      upsertMessages(document, payload.messages);
    },
    outcomeFailed(state, { payload }: PayloadAction<{ documentId: string; turnId: string; requestId: string }>) {
      const pending = state.documents[payload.documentId]?.pendingOutcomes[payload.turnId];
      if (pending?.requestId === payload.requestId) pending.status = "failed";
    },
    requestUpdated(state, { payload }: PayloadAction<ChatScope & { patch: Partial<ChatRequestState> }>) {
      const document = currentDocument(state, payload);
      if (document) Object.assign(document.request, payload.patch);
    },
    streamDeltaReceived(state, { payload }: PayloadAction<ChatScope & { requestId: string; delta: string }>) {
      const document = currentDocument(state, payload);
      if (document?.request.busy && document.request.requestId === payload.requestId) document.request.text += payload.delta;
    },
    progressReceived(state, { payload }: PayloadAction<ChatScope & { step: AiRequestProgressStep }>) {
      const document = currentDocument(state, payload);
      if (document) document.request.progress = [...advanceAiRequestProgress(document.request.progress, payload.step)];
    },
  },
});

export const chatActions = chatSlice.actions;
export default chatSlice.reducer;
export const selectDocumentChat = (state: { chat: ChatState }, documentId: string) =>
  state.chat.documents[documentId] ?? EMPTY_DOCUMENT;
export const selectChatSyncError = (state: { chat: ChatState }, documentId: string) =>
  Object.values(selectDocumentChat(state, documentId).pendingOutcomes).some((item) => item.status === "failed")
    ? "编辑或停止结果尚未同步到聊天服务，请重试同步。" : "";
