import type { LibraryDocumentType } from './library';

export type ContractSourceLocation = {
  occurrence: number; matchCount: number; before?: string; after?: string; quote?: string;
};
type SourceText = { id: string; title: string; text: string };
export type LibraryAnswerSource = SourceText & {
  itemId: string; section?: string; location?: ContractSourceLocation;
  documentType?: LibraryDocumentType | null; match?: 'name' | 'body';
  page?: number; pdfVersion?: string; htmlVersion?: string;
};
type AnswerSource = LibraryAnswerSource | (SourceText & {
  itemId?: never; jurisdiction: string; year: number; synthetic?: boolean;
});
type IndexFallback = ({ mode: 'lexical' } | { mode: 'hybrid'; vectorCoverage: 'partial' }) & {
  fallbackReason: 'vector-index-pending' | 'vector-index-deferred';
};
export type Message = {
  id?: string; role: string; content: string; status?: string; requestId?: string;
  kind?: string; stage?: string;
  citationDocumentId?: string; citationFilename?: string;
  attachmentContext?: { id: string; filename: string; revision: number; blockIds: string[] };
  attachmentClarification?: { questionMessageId: string; options: { id: string; filename: string }[] };
  materialClarification?: {
    questionMessageId: string;
    options: { kind: 'attachment' | 'library'; id: string; title: string }[];
  };
  summary?: { conclusion: string; points: { text: string; citationIds: string[] }[]; limitations: string };
  sources?: AnswerSource[];
  retrieval?: IndexFallback;
};
export type Conversation = { id: string; title?: string; messages: Message[]; libraryItemId?: string | null; revision?: number };
export type ChatState = {
  conversations: { id: string; title: string }[];
};
export type AssistantAiStatus = 'ready' | 'unconfigured' | 'unavailable';
