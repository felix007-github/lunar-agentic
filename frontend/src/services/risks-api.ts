import { API_BASE_URL } from "./api-config";
import serve from "./http-client";
import type { ContractSourceLocation } from "@/types/search";

export type RiskKind = "contract_expiry" | "acceptance_payment_review";
export type RiskUrgency = "overdue" | "due_soon" | "review" | "upcoming";
export type RiskResolutionStatus = "reviewed" | "false_positive" | "renewed" | "terminated";

export type RiskAssignee = {
  id: string;
  displayName: string;
  username: string;
};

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
  canAssign?: boolean;
  assigneeId?: string | null;
  assigneeName?: string | null;
  remindMe?: boolean;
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

export type ProcessedRisk = Pick<RiskItem, "id" | "itemId" | "evidenceId" | "version" | "kind" | "title" | "documentTitle" | "evidence" | "assigneeName"> & {
  status: RiskResolutionStatus;
  dueDate?: string | null;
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
  reminders: (signal?: AbortSignal) => serve.get<{ count: number }>("/risks/reminders", {
    baseURL: API_BASE_URL, signal, timeout: 10_000,
  }),
  assignees: (signal?: AbortSignal) => serve.get<{ items: RiskAssignee[] }>("/risks/assignees", {
    baseURL: API_BASE_URL, signal, timeout: 10_000,
  }),
  processed: (signal?: AbortSignal) => serve.get<{ items: ProcessedRisk[] }>("/risks/processed", { baseURL: API_BASE_URL, signal }),
  evidence: (itemId: string, evidenceId: string, version: string, signal?: AbortSignal) => serve.get<RiskSource>(
    `/risks/items/${encodeURIComponent(itemId)}/evidence/${encodeURIComponent(evidenceId)}`,
    { baseURL: API_BASE_URL, params: { version }, signal },
  ),
  assign: (item: RiskItem, assigneeId: string, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/assign`,
    { version: item.version, assigneeId, expectedAssigneeId: item.assigneeId ?? null },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
  resolve: (item: RiskItem, status: RiskResolutionStatus, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/resolve`,
    item.kind === "contract_expiry"
      ? { version: item.version, status, expectedAssigneeId: item.assigneeId }
      : { version: item.version, status },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
  undo: (item: ProcessedRisk, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/undo`,
    { version: item.version, processedAt: item.processedAt },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
};
