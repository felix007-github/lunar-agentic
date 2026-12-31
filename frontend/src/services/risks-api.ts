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
  assignedAt?: string | null;
  remindMe?: boolean;
  reassignmentReason?: "disabled" | "read_only" | "unavailable";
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
  dateReviews?: { documentTitle: string; quote: string; sourceUrl: string }[];
  coverage: { scanned: number; unavailable: number; pending?: number };
};

export type ProcessedRisk = Pick<RiskItem, "id" | "itemId" | "evidenceId" | "version" | "kind" | "title" | "documentTitle" | "evidence" | "assigneeName"> & {
  status: RiskResolutionStatus;
  dueDate?: string | null;
  actorName: string;
  processedAt: string;
  canUndo: boolean;
};

export type RiskEventScope = Pick<RiskItem, "itemId" | "version" | "evidenceId">;

export type RiskEvent = RiskEventScope & {
  id: string;
  kind: RiskKind;
  documentTitle: string;
  action: "assigned" | "reassigned" | "unassigned" | "assignment_snapshot" | "undone" | RiskResolutionStatus;
  actorName: string;
  occurredAt: string;
  previousAssigneeName: string | null;
  assigneeName: string | null;
  previousStatus: RiskResolutionStatus | null;
  currentVersion: boolean;
};

export type RiskEventPage = { items: RiskEvent[]; total: number; page: number; size: number };

type RiskSource = {
  quote: string;
  section?: string;
  location?: ContractSourceLocation;
  page?: number | null;
  version: string;
};

// Preserve the server timestamp verbatim, including sub-millisecond precision.
function assignmentSnapshot(item: RiskItem) {
  return {
    version: item.version,
    expectedAssigneeId: item.assigneeId ?? null,
    expectedAssignedAt: item.assignedAt ?? null,
  };
}

export const risksApi = {
  list: (signal?: AbortSignal) => serve.get<RiskDashboard>("/risks", { baseURL: API_BASE_URL, signal }),
  reminders: (signal?: AbortSignal) => serve.get<{ count: number; reassignCount?: number }>("/risks/reminders", {
    baseURL: API_BASE_URL, signal, timeout: 10_000,
  }),
  assignees: (signal?: AbortSignal) => serve.get<{ items: RiskAssignee[] }>("/risks/assignees", {
    baseURL: API_BASE_URL, signal, timeout: 10_000,
  }),
  processed: (signal?: AbortSignal) => serve.get<{ items: ProcessedRisk[] }>("/risks/processed", { baseURL: API_BASE_URL, signal }),
  events: (page: number, size: number, scope?: RiskEventScope, signal?: AbortSignal) =>
    serve.get<RiskEventPage>("/risks/events", {
      baseURL: API_BASE_URL, signal, timeout: 10_000,
      params: {
        page, size,
        ...(scope && { itemId: scope.itemId, version: scope.version, evidenceId: scope.evidenceId }),
      },
    }),
  evidence: (itemId: string, evidenceId: string, version: string, signal?: AbortSignal) => serve.get<RiskSource>(
    `/risks/items/${encodeURIComponent(itemId)}/evidence/${encodeURIComponent(evidenceId)}`,
    { baseURL: API_BASE_URL, params: { version }, signal },
  ),
  assign: (item: RiskItem, assigneeId: string, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/assign`,
    { ...assignmentSnapshot(item), assigneeId },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
  unassign: (item: RiskItem, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/unassign`,
    assignmentSnapshot(item),
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
  resolve: (item: RiskItem, status: RiskResolutionStatus, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/resolve`,
    item.kind === "contract_expiry"
      ? { ...assignmentSnapshot(item), status }
      : { version: item.version, status },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
  undo: (item: ProcessedRisk, signal?: AbortSignal) => serve.post<void>(
    `/risks/items/${encodeURIComponent(item.itemId)}/evidence/${encodeURIComponent(item.evidenceId)}/undo`,
    { version: item.version, processedAt: item.processedAt },
    { baseURL: API_BASE_URL, signal, timeout: 10_000 },
  ),
};
