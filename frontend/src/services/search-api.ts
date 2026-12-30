import { sessionRequestSignal } from './authenticated-fetch.mjs';
import { LEGAL_API, request } from './operations-api';
import type { AssistantAiStatus, ChatState, Conversation } from '../types/search';

export const searchApi = {
  state: (signal?: AbortSignal) => request<ChatState>(LEGAL_API, '/state', undefined, signal),
  aiStatus: (signal: AbortSignal) => request<{ status: AssistantAiStatus }>(LEGAL_API, '/ai-status', undefined, signal),
  conversation: (id: string, signal?: AbortSignal) => request<Conversation>(LEGAL_API, '/conversations/' + encodeURIComponent(id), undefined, signal),
  forRequest: (id: string, signal?: AbortSignal) => request<Conversation>(LEGAL_API, '/chat/requests/' + encodeURIComponent(id), undefined, signal),
  createConversation: (signal?: AbortSignal, libraryItemId?: string) =>
    request<Conversation>(LEGAL_API, '/conversations', { libraryItemId }, signal),
  clearLibraryScope: (id: string, signal?: AbortSignal) =>
    request<Conversation>(LEGAL_API, '/conversations/' + encodeURIComponent(id) + '/library-scope', { libraryItemId: null }, signal, 'PATCH'),
  renameConversation: (id: string, title: string, signal?: AbortSignal) => request<Conversation>(LEGAL_API, '/conversations/' + encodeURIComponent(id), { title }, signal, 'PATCH'),
  deleteConversation: (id: string, signal?: AbortSignal) => request<{ deleted: string }>(LEGAL_API, '/conversations/' + encodeURIComponent(id), undefined, signal, 'DELETE'),
  async recordChatMetrics(metrics: { requestId: string; firstVisibleReplyMs: number; totalMs: number }, signal?: AbortSignal) {
    try {
      await fetch(LEGAL_API + '/chat/metrics', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(metrics),
        signal: sessionRequestSignal(signal),
      });
    } catch { /* Metrics delivery must stay independent of chat. */ }
  },
  chatEndpoint: LEGAL_API + '/chat',
};
