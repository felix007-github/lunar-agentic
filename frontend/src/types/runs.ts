export type PlatformStep = {
  id: string; kind: string; name: string;
  status: 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted' | 'skipped';
  startedAt?: string; finishedAt?: string; durationMs?: number; input?: unknown; output?: unknown;
};
export type PlatformArtifact = {
  id: string; kind: string; status: 'pending' | 'accepted' | 'rejected' | 'obsolete' | 'recorded';
  preview: unknown; metadata: Record<string, unknown>;
};
export type PlatformRun = {
  schemaVersion: 'agent-run/v1'; id: string; application: 'studio' | 'legal-search'; kind: string; title: string;
  subject: { type: 'document' | 'conversation'; id: string; revision?: number };
  correlation: { turnId?: string; requestIds?: string[]; conversationId?: string };
  status: 'running' | 'waiting_for_user' | 'completed' | 'failed' | 'cancelled' | 'interrupted';
  revision: number; createdAt: string; updatedAt: string;
  execution: { engine: string; workflow: string; version: string };
  steps: PlatformStep[]; artifacts: PlatformArtifact[];
  events: { id: string; sequence: number; type: string; occurredAt: string; data: unknown }[]; error?: string;
};
