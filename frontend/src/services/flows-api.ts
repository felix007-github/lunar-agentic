import { RSI_API, request } from './operations-api';
import type { Eligibility, FlowState, ImprovementRun, ReviewRecord } from '../types/flows';

export const flowsApi = {
  state: (signal?: AbortSignal) => request<FlowState>(RSI_API, '/legal', undefined, signal),
  reviews: (signal?: AbortSignal) => request<{ cases: ReviewRecord[] }>(RSI_API, '/review?collection=all', undefined, signal),
  review: (id: string, signal?: AbortSignal) => request<ReviewRecord>(RSI_API, '/review/cases/' + encodeURIComponent(id), undefined, signal),
  eligibility: (id: string, signal?: AbortSignal) => request<Eligibility>(RSI_API, '/legal/reviews/' + encodeURIComponent(id), undefined, signal),
  improvement: (id: string, signal?: AbortSignal) => request<ImprovementRun>(RSI_API, '/legal/runs/' + encodeURIComponent(id), undefined, signal),
  startImprovement: (record: ReviewRecord, signal?: AbortSignal) => request<{ run: ImprovementRun }>(RSI_API, '/legal/runs', {
    dataScope: 'selected_request', sourceReviewId: record.id, expectedFingerprint: record.fingerprint, expectedReviewRevision: record.revision,
  }, signal),
};
