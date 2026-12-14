export type CitationDocumentSummary = {
  counts: { accepted: number };
  analysisStatus?: string;
};

export type CitationDocument = CitationDocumentSummary & { previewHtml: string };
