import type { Message } from './search';

export type Collection = { category?: string; label?: string; reasons?: string[]; conversationId?: string };
export type ExecutionInfo = { engine: 'langgraph'; graph: 'legal-search/v1'; version: string };
export type ReviewRecord = {
  id: string; title: string; revision: number; fingerprint: string; importedAt: string;
  source: { kind: string; recordId: string }; collection?: Collection;
  messages: Message[]; turns: unknown[];
};
export type BusinessConversation = { id: string; title: string; updatedAt: string; requestIds?: string[] };
export type ConversationItem = BusinessConversation & { cases: ReviewRecord[]; requestIds: string[]; issueCount: number };
export type ImprovementRun = {
  id: string; status: string; createdAt: string; sourceRequestId?: string; sourceReviewId?: string;
  source?: { requestId?: string; reviewId?: string }; [key: string]: unknown;
};
export type FlowState = { business: { online: boolean; conversations: BusinessConversation[] }; runs: ImprovementRun[]; running?: boolean };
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

export type Eligibility = { eligible: boolean; running?: boolean; reason: string; runs: ImprovementRun[] };
