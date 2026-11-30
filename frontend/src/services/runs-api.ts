import { FLOWS_API, request } from './operations-api';
import type { PlatformRun } from '../types/runs';

const filter = (application: string) => application ? '?application=' + encodeURIComponent(application) : '';
export const runsApi = {
  list: (application: string, signal: AbortSignal) => request<{ items: PlatformRun[] }>(FLOWS_API, '/runs' + filter(application), undefined, signal),
  detail: (id: string, application: string, signal: AbortSignal) => request<PlatformRun>(FLOWS_API, '/runs/' + encodeURIComponent(id) + filter(application), undefined, signal),
};
