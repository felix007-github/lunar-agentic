export type ChatRun = {
  requestId: string; conversationId: string;
  status: 'running' | 'interrupted' | 'complete' | 'failed' | 'cancelled';
  stage: { id: string; text: string }; updatedAt: string; resumable: boolean; reason?: string;
  completedSteps?: string[]; nextSteps?: string[];
};
export type Message = {
  id?: string; role: string; content: string; status?: string; requestId?: string;
  kind?: string; stage?: string; skillId?: string;
  run?: ChatRun;
  summary?: { conclusion: string; points: { text: string; citationIds: string[] }[]; limitations: string };
  sources?: { id: string; title: string; jurisdiction: string; year: number; text: string }[];
};
export type Conversation = { id: string; title?: string; messages: Message[] };
export type ChatState = {
  configured: boolean; conversations: { id: string; title: string }[];
  tasks: { id: string; question: string }[];
};
export type Collection = { category?: string; label?: string; reasons?: string[]; conversationId?: string };
export type ExecutionInfo = { engine: 'langgraph'; graph: 'legal-search/v1'; version: string };
export type ReviewRecord = {
  id: string; title: string; revision: number; fingerprint: string; importedAt: string;
  source: { kind: string; recordId: string }; collection?: Collection;
  messages: Message[]; turns: unknown[];
};
export type BusinessConversation = { id: string; title: string; updatedAt: string; requestIds?: string[] };
export type ConversationItem = BusinessConversation & { cases: ReviewRecord[]; requestIds: string[]; issueCount: number };
export type Run = {
  id: string; status: string; createdAt: string; sourceRequestId?: string; sourceReviewId?: string;
  source?: { requestId?: string; reviewId?: string }; [key: string]: unknown;
};
export type FlowState = { business: { online: boolean; conversations: BusinessConversation[] }; runs: Run[]; running?: boolean };
export type NodeData = {
  caseId?: string; requestId?: string; message?: Message;
  execution?: ExecutionInfo;
  step?: { input?: unknown; output?: unknown }; 步骤?: { input?: unknown; output?: unknown };
  note?: string; collection?: Collection; importedAt?: string; [key: string]: unknown;
};
export type FlowNode = { id: string; title: string; description: string; status: string; x: number; y: number; data?: NodeData };
export type FlowEdge = { from: string; to: string; route?: string; label?: string; active?: boolean };
export type FlowGraph = {
  nodes: FlowNode[]; edges: FlowEdge[]; width: number; height: number; note?: string;
  groups?: { id: string; title: string; description: string; y: number }[];
};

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
export type Eligibility = { eligible: boolean; running?: boolean; reason: string; runs: Run[] };
