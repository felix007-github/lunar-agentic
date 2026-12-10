export type ChatRun = {
  requestId: string; conversationId: string;
  status: 'running' | 'interrupted' | 'complete' | 'failed' | 'cancelled';
  stage: { id: string; text: string }; updatedAt: string; resumable: boolean; reason?: string;
  completedSteps?: string[]; nextSteps?: string[];
};
export type Message = {
  id?: string; role: string; content: string; status?: string; requestId?: string;
  kind?: string; stage?: string; skillId?: string;
  citationDocumentId?: string; citationFilename?: string;
  attachmentContext?: { id: string; filename: string; revision: number; blockIds: string[] };
  attachmentClarification?: { questionMessageId: string; options: { id: string; filename: string }[] };
  run?: ChatRun;
  summary?: { conclusion: string; points: { text: string; citationIds: string[] }[]; limitations: string };
  sources?: { id: string; title: string; jurisdiction: string; year: number; text: string; synthetic?: boolean }[];
};
export type Conversation = { id: string; title?: string; messages: Message[] };
export type ChatState = {
  configured: boolean; conversations: { id: string; title: string }[];
  tasks: { id: string; question: string }[];
};
