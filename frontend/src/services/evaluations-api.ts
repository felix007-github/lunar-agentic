import { RSI_API, request } from './operations-api';
import type { EvaluationCatalog, EvaluationRun, EvaluationRunItem } from '../types/evaluations';

export const evaluationsApi = {
  catalog: (signal: AbortSignal) => request<EvaluationCatalog>(RSI_API, '/evaluations/catalog', undefined, signal),
  list: (signal: AbortSignal) => request<{ items: EvaluationRunItem[] }>(RSI_API, '/evaluations/runs', undefined, signal),
  detail: (id: string, signal: AbortSignal) => request<EvaluationRun>(RSI_API, '/evaluations/runs/' + encodeURIComponent(id), undefined, signal),
  start: (body: unknown) => request<{ run: EvaluationRun }>(RSI_API, '/evaluations/runs', body),
  cancel: (id: string) => request<{ run: EvaluationRun }>(RSI_API, '/evaluations/runs/' + encodeURIComponent(id) + '/cancel', {}),
};
