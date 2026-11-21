import {
  LUNAR_INLINE_FORMATTING_TAG_NAMES,
  type LunarInlineFormattingTagName,
} from '@mache-hangar/lunar-editor-core/formatting/types';
import type { AiEditNodeOperation, AiNodeCandidate } from './node-operations';
export type {
  AiEditNodeOperation,
  AiNodeAnchor,
  AiNodeCandidate,
  AiNodeContent,
} from './node-operations';

/** Wire protocol version shared by the editor client and the AI backend. */
export const AI_EDIT_PROTOCOL_VERSION = 'lunar-ai-edit/v1' as const;

/**
 * Source text offsets use JavaScript string offsets. One astral Unicode
 * character (for example an emoji) therefore occupies two offset units.
 */
export const AI_TEXT_OFFSET_UNIT = 'utf16-code-unit' as const;
export const AI_MAX_EDIT_OPERATIONS = 100;
export const AI_MAX_DOCUMENT_EDIT_CANDIDATES = 5_000;
export const AI_MAX_DOCUMENT_STRUCTURE_BLOCKS = 5_000;
export const AI_DOCUMENT_STRUCTURE_VERSION = 'semantic-blocks/v1' as const;
export const AI_MAX_DOCUMENT_SUMMARY_CHUNKS = 64;
export const AI_SUMMARY_CHUNK_CONTENT_CHARACTERS = 60_000;
export const AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS = 32_000;
export const AI_MAX_CONTEXT_CONTENT_CHARACTERS = 100_000;
export const AI_MAX_TRUNCATED_SOURCE_KEYS = 1_000;
export const AI_MAX_CONVERSATION_EXCHANGES = 6;
export const AI_MAX_CONVERSATION_CONTENT_CHARACTERS = 12_000;

export type AiEditProtocolVersion = typeof AI_EDIT_PROTOCOL_VERSION;
export type AiTextOffsetUnit = typeof AI_TEXT_OFFSET_UNIT;

/** Inline elements that may be introduced by an AI formatting proposal. */
export const AI_INLINE_FORMATTING_TAG_NAMES = LUNAR_INLINE_FORMATTING_TAG_NAMES;
export type AiInlineFormattingTagName = LunarInlineFormattingTagName;

export type AiLiteralFormattingTargetScope = 'matches' | 'containing-blocks';

export type AiEditRequestMode =
  | 'edit'
  | 'scope-resolution'
  | 'summary-chunk'
  | 'summary-reduce';

export type AiContextScope =
  | 'focused-block'
  | 'surrounding'
  | 'document-outline'
  | 'full-document';

export type AiConversationEditOutcome = 'message' | 'accepted' | 'rejected';

/**
 * One completed exchange from an earlier request. Pending proposals are not
 * added until the user accepts or rejects them.
 */
export type AiConversationExchange = {
  instruction: string;
  response: string;
  outcome: AiConversationEditOutcome;
  /**
   * Text-only semantic reference for follow-up instructions such as "edit the
   * sentence from the previous turn again". Coordinates are deliberately not
   * retained because they may be stale after an accepted edit.
   */
  edit?: {
    before: string;
    after: string;
  };
};

export type AiConversationContext = {
  exchanges: readonly AiConversationExchange[];
  truncated: boolean;
};

export type AiDocumentVersion = {
  generation: number;
  revision: number;
};

export type AiSourceAttributeContext = {
  name: string;
  value: string;
  namespace?: string;
  prefix?: string;
};

export type AiSourceNodeKind =
  | 'root'
  | 'element'
  | 'text'
  | 'comment'
  | 'doctype';

/** A JSON-safe, deliberately small view of a SourceDocument node. */
export type AiSourceNodeContext = {
  sourceKey: string;
  kind: AiSourceNodeKind;
  parentSourceKey?: string;
  tagName?: string;
  attributes?: readonly AiSourceAttributeContext[];
  text?: string;
  html?: string;
};

export type AiTextRangeAnchor = {
  sourceKey: string;
  from: number;
  to: number;
  expectedText: string;
};

/**
 * One visual text selection that crosses SourceTextNode boundaries but remains
 * inside a single canonicalizable SourceUnit (for example one paragraph).
 * Ranges are ordered in source-tree reading order. expectedText is the exact
 * visible ProseMirror selection and may differ from concatenated raw source
 * text when the browser normalizes HTML whitespace.
 */
export type AiMultiTextRangeAnchor = {
  sourceUnitKey: string;
  ranges: readonly AiTextRangeAnchor[];
  expectedText: string;
};

/**
 * One visible selection spanning two or more sibling paragraph-like
 * SourceUnits. Only the boundary text slices are repeated here; the ordered
 * unit keys and the stable parent anchor the structural interval in between.
 */
export type AiMultiBlockTextRangeAnchor = {
  parentSourceKey: string;
  sourceUnitKeys: readonly string[];
  start: AiTextRangeAnchor;
  end: AiTextRangeAnchor;
  expectedText: string;
};

/** A single trusted math element whose canonical value lives in data-latex. */
export type AiMathNodeAnchor = {
  sourceKey: string;
  expectedTagName: 'span' | 'p';
  expectedDisplay: 'inline' | 'block';
  expectedLatex: string;
};

/** Request-local ordered formula candidate inside the selection or document. */
export type AiMathEditCandidate = {
  candidateId: string;
  display: 'inline' | 'block';
  latex: string;
  target: AiMathNodeAnchor;
};

export type AiSelectionContext =
  | { kind: 'none' }
  | {
      kind: 'text';
      range: AiTextRangeAnchor;
    }
  | {
      kind: 'multi_text';
      target: AiMultiTextRangeAnchor;
    }
  | {
      kind: 'multi_block_text';
      target: AiMultiBlockTextRangeAnchor;
    }
  | {
      kind: 'math';
      target: AiMathNodeAnchor;
    }
  | {
      kind: 'node';
      sourceKey: string;
      expectedKind: AiSourceNodeKind;
      expectedTagName?: string;
    };

export type AiDocumentOutlineItem = {
  sourceKey: string;
  level: number;
  title: string;
};

export const AI_DOCUMENT_STRUCTURE_BLOCK_KINDS = [
  'section',
  'heading',
  'paragraph',
  'list',
  'list-item',
  'table',
  'table-section',
  'table-row',
  'table-cell',
  'quote',
  'code',
  'caption',
  'figure',
  'math',
  'other',
] as const;

export type AiDocumentStructureBlockKind =
  (typeof AI_DOCUMENT_STRUCTURE_BLOCK_KINDS)[number];

/**
 * A request-local semantic view of one document block. IDs express structure
 * only and deliberately cannot be used as SourceDocument edit coordinates.
 */
export type AiDocumentStructureBlock = {
  blockId: string;
  kind: AiDocumentStructureBlockKind;
  tagName: string;
  parentId?: string;
  /** Ordered heading block IDs that own this block. */
  sectionPath?: readonly string[];
  text?: string;
  /** h1-h6 level. */
  level?: number;
  /** List metadata. */
  ordered?: boolean;
  depth?: number;
  ordinal?: number;
  /** One-based table coordinates and safe span metadata. */
  rowIndex?: number;
  columnIndex?: number;
  header?: boolean;
  rowSpan?: number;
  columnSpan?: number;
  /** Formula metadata. */
  display?: 'inline' | 'block';
  latex?: string;
};

export type AiDocumentStructure = {
  version: typeof AI_DOCUMENT_STRUCTURE_VERSION;
  blocks: readonly AiDocumentStructureBlock[];
  truncated: boolean;
};

export type AiDocumentSummaryPart = {
  chunkIndex: number;
  totalChunks: number;
  overview: string;
  keyPoints: readonly string[];
};

export type AiSummaryChunkDescriptor = {
  chunkIndex: number;
  totalChunks: number;
};

/**
 * A request-local, exactly mapped SourceTextNode that the model may choose
 * when there is no text selection. `target` is removed before the prompt is
 * sent to the model; only the trusted AI service resolves candidateId back to
 * this source range.
 */
export type AiDocumentEditCandidate = {
  candidateId: string;
  tagName: string;
  text: string;
  blockText?: string;
  target: AiTextRangeAnchor;
};

/**
 * A semantic retrieval unit. It deliberately contains opaque request-local
 * candidate IDs rather than SourceDocument coordinates. Exact targets are
 * rebuilt from the current editor state after retrieval.
 */
export type AiRetrievalChunk = {
  chunkId: string;
  tagName: string;
  text: string;
  candidateIds: readonly string[];
};

export type AiRetrievalCatalog = {
  baseVersion: AiDocumentVersion;
  totalCandidateCount: number;
  totalCandidateCharacters: number;
  chunks: readonly AiRetrievalChunk[];
};

/**
 * Budget for optional source content (`text`, `html`, and outline titles).
 * The exact selected text is an edit anchor and is deliberately not truncated.
 */
export type AiEditorContextBudget = {
  maxContentCharacters: number;
  usedContentCharacters: number;
  truncated: boolean;
  omittedNearbyNodeCount: number;
  truncatedSourceKeys: readonly string[];
};

export type AiEditorContext = {
  selection: AiSelectionContext;
  nodeCandidates?: readonly AiNodeCandidate[];
  nodeCandidatesTruncated?: boolean;
  documentStructure?: AiDocumentStructure;
  documentSummaryParts?: readonly AiDocumentSummaryPart[];
  mathEditCandidates?: readonly AiMathEditCandidate[];
  mathEditCandidatesTruncated?: boolean;
  focusNode?: AiSourceNodeContext;
  ancestors?: readonly AiSourceNodeContext[];
  nearbyNodes?: readonly AiSourceNodeContext[];
  outline?: readonly AiDocumentOutlineItem[];
  outlineTruncated?: boolean;
  editCandidates?: readonly AiDocumentEditCandidate[];
  editCandidatesTruncated?: boolean;
  /** Literal replacement whose matches are exhaustively covered by candidates. */
  editCandidatesCompleteForLiteral?: {
    matchText: string;
    replacementText: string;
  };
  /** Literal formatting whose matches are exhaustively covered by candidates. */
  editCandidatesCompleteForLiteralFormatting?: {
    matchText: string;
    targetScope: AiLiteralFormattingTargetScope;
    addTags: readonly AiInlineFormattingTagName[];
    removeTags: readonly AiInlineFormattingTagName[];
  };
  budget?: AiEditorContextBudget;
};

export type AiEditOperationType =
  | 'replace_text'
  | 'wrap_selection'
  | 'format_selection'
  | 'replace_selection'
  | 'replace_block_range'
  | 'set_math_latex'
  | 'insert_math'
  | 'upsert_summary'
  | 'edit_node';

/**
 * All operation targets in one proposal are resolved against baseVersion, not
 * against the result of a preceding operation in the same array.
 */
export type AiReplaceTextOperation = {
  operationId: string;
  type: 'replace_text';
  target: AiTextRangeAnchor;
  value: string;
};

/** Add/remove supported inline elements on one non-empty trusted text range. */
export type AiFormatSelectionOperation = {
  operationId: string;
  type: 'format_selection';
  target: AiTextRangeAnchor;
  addTags: readonly AiInlineFormattingTagName[];
  removeTags: readonly AiInlineFormattingTagName[];
};

/** @deprecated Use format_selection with addTags and removeTags. */
export type AiWrapSelectionOperation = {
  operationId: string;
  type: 'wrap_selection';
  target: AiTextRangeAnchor;
  tagName: AiInlineFormattingTagName;
};

export type AiReplaceSelectionOperation = {
  operationId: string;
  type: 'replace_selection';
  target: AiMultiTextRangeAnchor;
  value: string;
};

export type AiReplaceBlockRangeOperation = {
  operationId: string;
  type: 'replace_block_range';
  target: AiMultiBlockTextRangeAnchor;
  /** P3 deliberately produces one paragraph, so CR/LF are not allowed. */
  value: string;
};

export type AiSetMathLatexOperation = {
  operationId: string;
  type: 'set_math_latex';
  target: AiMathNodeAnchor;
  value: string;
};

/**
 * A new inline formula placed immediately before or after one trusted text
 * selection. The selected text is retained and supplies the insertion anchor.
 */
export type AiInsertMathOperation = {
  operationId: string;
  type: 'insert_math';
  target: {
    anchor: AiTextRangeAnchor;
    placement: 'before' | 'after';
    display: 'inline';
  };
  /** Delimiter-free LaTeX source. */
  value: string;
};

export type AiUpsertSummaryOperation = {
  operationId: string;
  type: 'upsert_summary';
  templateId: 'document-summary-v1';
  value: {
    title: string;
    overview: string;
    keyPoints: readonly string[];
  };
};

export type AiEditOperation =
  | AiEditNodeOperation
  | AiReplaceTextOperation
  | AiWrapSelectionOperation
  | AiFormatSelectionOperation
  | AiReplaceSelectionOperation
  | AiReplaceBlockRangeOperation
  | AiSetMathLatexOperation
  | AiInsertMathOperation
  | AiUpsertSummaryOperation;

export type AiEditRequest = {
  protocolVersion: AiEditProtocolVersion;
  offsetUnit: AiTextOffsetUnit;
  requestId: string;
  conversationId: string;
  documentId: string;
  baseVersion: AiDocumentVersion;
  instruction: string;
  /** Optional AI preprocessing pass; absence means a normal edit request. */
  requestMode?: AiEditRequestMode;
  /** Required only for one map-stage request in a large-document summary. */
  summaryChunk?: AiSummaryChunkDescriptor;
  allowedOperations: readonly AiEditOperationType[];
  context: AiEditorContext;
  /** Optional so existing v1 clients remain wire-compatible. */
  contextScope?: AiContextScope;
  /** Optional so existing v1 clients remain wire-compatible. */
  conversation?: AiConversationContext;
};

/** A proposal is inert until the editor validates and explicitly applies it. */
export type AiEditProposal = {
  protocolVersion: AiEditProtocolVersion;
  offsetUnit: AiTextOffsetUnit;
  requestId: string;
  proposalId: string;
  baseVersion: AiDocumentVersion;
  summary: string;
  operations: readonly AiEditOperation[];
};

export type AiEditRejectionCode =
  | 'unsupported-protocol-version'
  | 'invalid-proposal'
  | 'request-mismatch'
  | 'source-state-unavailable'
  | 'source-state-not-synchronized'
  | 'source-map-stale'
  | 'stale-generation'
  | 'stale-revision'
  | 'target-not-found'
  | 'target-not-text'
  | 'invalid-target-range'
  | 'target-unmapped'
  | 'expected-text-mismatch'
  | 'overlapping-operations'
  | 'unsupported-operation'
  | 'source-mutation-failed'
  | 'source-projection-mismatch';

export type AiEditRejection = {
  code: AiEditRejectionCode;
  message: string;
  requestId?: string;
  proposalId?: string;
  operationId?: string;
  currentVersion?: AiDocumentVersion;
};
