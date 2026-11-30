import { FLOWS_API, request } from './operations-api';
import type { FlowState, ReviewRecord } from '../types/flows';

export const flowsApi = {
  state: (signal?: AbortSignal) => request<FlowState>(FLOWS_API, '/state', undefined, signal),
  reviews: (signal?: AbortSignal) => request<{ cases: ReviewRecord[] }>(FLOWS_API, '/records', undefined, signal),
  review: (id: string, signal?: AbortSignal) => request<ReviewRecord>(FLOWS_API, '/records/' + encodeURIComponent(id), undefined, signal),
};
