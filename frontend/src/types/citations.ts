export type CitationStatus = "pending" | "accepted" | "rejected";
export type CitationKind =
  | "case"
  | "statute"
  | "regulation"
  | "article"
  | "other";
export type CitationCandidate = {
  id: string;
  blockId: string;
  start: number;
  end: number;
  quote: string;
  kind: CitationKind;
  status: CitationStatus;
  context: string;
};
export type CitationDocumentSummary = {
  id: string;
  filename: string;
  conversationId?: string;
  createdAt: string;
  updatedAt: string;
  revision: number;
  analysisStatus:
    | "not_started"
    | "running"
    | "completed"
    | "failed"
    | "interrupted";
  analysisMessage: string;
  progress: { completed: number; total: number };
  textCharacters: number;
  existingCount: number;
  candidateCount: number;
  counts: Record<CitationStatus, number>;
};
export type CitationDocument = CitationDocumentSummary & {
  candidates: CitationCandidate[];
  previewHtml: string;
};
