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
export const SUMMARY_COMMAND =
  "Generate an English summary of the complete document. Return the title, overview, and key points in English, then insert or update the fixed summary template at the start of the editor.";
