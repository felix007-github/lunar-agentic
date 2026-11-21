import {
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
} from "../../../../editor/plugins/ai/protocol";
export const SMART_CONTEXT_SCOPE = "full-document" as const;

export const BASE_CONTEXT_OPTIONS = {
  includeNodeCandidates: true,
  nearbySiblingCount: 0,
  includeOutline: true,
  maxOutlineItems: 100,
  includeDocumentEditCandidates: false,
  includeDocumentMathCandidates: true,
  maxContentCharacters: AI_MAX_CONTEXT_CONTENT_CHARACTERS,
} as const;

export const COMPLETE_DOCUMENT_CONTEXT_OPTIONS = {
  includeNodeCandidates: true,
  nearbySiblingCount: 0,
  includeOutline: true,
  maxOutlineItems: 100,
  includeDocumentEditCandidates: true,
  includeDocumentMathCandidates: true,
  maxDocumentEditCandidates: AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  maxContentCharacters: AI_MAX_CONTEXT_CONTENT_CHARACTERS,
} as const;

export const SUMMARY_DOCUMENT_CONTEXT_OPTIONS = {
  nearbySiblingCount: 0,
  includeOutline: false,
  includeDocumentEditCandidates: false,
  includeDocumentMathCandidates: false,
  includeDocumentStructure: true,
  maxDocumentStructureBlocks: AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
  maxContentCharacters: AI_MAX_CONTEXT_CONTENT_CHARACTERS,
} as const;

export const RETRIEVED_DOCUMENT_CONTEXT_OPTIONS = {
  ...COMPLETE_DOCUMENT_CONTEXT_OPTIONS,
  includeOutline: true,
} as const;

export const RETRIEVAL_CHUNK_LIMIT = 30;

function readPositiveInteger(value: string | undefined, fallback: number): number {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : fallback;
}

/**
 * Dev/test override: documents above these limits switch to hybrid retrieval.
 * Lowering them in `.env.development` exercises the BGE-M3/Qdrant path on
 * medium documents, at the cost of showing the model fewer candidates.
 * Production defaults stay at the full context budget.
 */
export const RETRIEVAL_TRIGGER_CHARACTERS = readPositiveInteger(
  import.meta.env.VITE_AI_RETRIEVAL_TRIGGER_CHARACTERS,
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
);

export const RETRIEVAL_TRIGGER_CANDIDATES = readPositiveInteger(
  import.meta.env.VITE_AI_RETRIEVAL_TRIGGER_CANDIDATES,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
);
export const SUMMARY_COMMAND =
  "Generate an English summary of the complete document. Return the title, overview, and key points in English, then insert or update the fixed summary template at the start of the editor.";
