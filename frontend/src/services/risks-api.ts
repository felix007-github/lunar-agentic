import { API_BASE_URL } from "./api-config";
import serve from "./http-client";
import type { ContractSourceLocation } from "@/types/search";

export type RiskKind = "contract_expiry" | "acceptance_payment_review";
export type RiskUrgency = "overdue" | "due_soon" | "review" | "upcoming";
export type RiskResolutionStatus = "reviewed" | "false_positive";

export type RiskEvidence = {
  quote: string;
  sourceUrl: string | null;
};

export type RiskItem = {
  id: string;
  itemId: string;
  evidenceId: string;
  version: string;
  canResolve: boolean;
  kind: RiskKind;
  title: string;
  documentTitle: string;
  summary: string;
  dueDate: string | null;
  urgency: RiskUrgency;
  evidence: RiskEvidence[];
};

export type RiskDashboard = {
  items: RiskItem[];
  coverage: { scanned: number; unavailable: number };
};

export type ProcessedRisk = Pick<RiskItem, "id" | "itemId" | "evidenceId" | "version" | "title" | "documentTitle" | "evidence"> & {
  status: RiskResolutionStatus;
  actorName: string;
  processedAt: string;
  canUndo: boolean;
};

type RiskSource = {
  quote: string;
  section?: string;
  location?: ContractSourceLocation;
  page?: number | null;
  version: string;
};

export const risksApi = {
  list: (signal?: AbortSignal) => serve.get<RiskDashboard>("/risks", { baseURL: API_BASE_URL, signal }),
  processed: (signal?: AbortSignal) => serve.get<{ items: ProcessedRisk[] }>("/risks/processed", { baseURL: API_BASE_URL, signal }),
  evidence: (itemId: string, evidenceId: string, version: string, signal?: AbortSignal) => serve.get<RiskSource>(
    `/risks/items/${encodeURIComponent(itemId)}/evidence/${encodeURIComponent(evidenceId)}`,
    { baseURL: API_BASE_URL, params: { version }, signal },
  ),
  resolve: (item: RiskItem, status: RiskResolutionStatus, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/resolve`,
    { version: item.version, status },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
  undo: (item: ProcessedRisk, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/undo`,
    { version: item.version, processedAt: item.processedAt },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
};
