import { LEGAL_API, request } from './operations-api';
import type { AssistantAiStatus, ChatState, Conversation } from '../types/search';

export const searchApi = {
  state: (signal?: AbortSignal) => request<ChatState>(LEGAL_API, '/state', undefined, signal),
  aiStatus: (signal: AbortSignal) => request<{ status: AssistantAiStatus }>(LEGAL_API, '/ai-status', undefined, signal),
  conversation: (id: string, signal?: AbortSignal) => request<Conversation>(LEGAL_API, '/conversations/' + encodeURIComponent(id), undefined, signal),
  forRequest: (id: string, signal?: AbortSignal) => request<Conversation>(LEGAL_API, '/chat/requests/' + encodeURIComponent(id), undefined, signal),
  createConversation: (signal?: AbortSignal) => request<Conversation>(LEGAL_API, '/conversations', {}, signal),
  renameConversation: (id: string, title: string, signal?: AbortSignal) => request<Conversation>(LEGAL_API, '/conversations/' + encodeURIComponent(id), { title }, signal, 'PATCH'),
  deleteConversation: (id: string, signal?: AbortSignal) => request<{ deleted: string }>(LEGAL_API, '/conversations/' + encodeURIComponent(id), undefined, signal, 'DELETE'),
  chatEndpoint: LEGAL_API + '/chat',
};
