export const AI_EDIT_PROTOCOL_VERSION = "lunar-ai-edit/v1" as const;
export const AI_TEXT_OFFSET_UNIT = "utf16-code-unit" as const;
export const AI_MAX_EDIT_OPERATIONS = 100;
export const AI_MAX_DOCUMENT_EDIT_CANDIDATES = 5_000;
export const AI_MAX_DOCUMENT_STRUCTURE_BLOCKS = 5_000;
export const AI_DOCUMENT_STRUCTURE_VERSION = "semantic-blocks/v1" as const;
export const AI_MAX_DOCUMENT_SUMMARY_CHUNKS = 64;
export const AI_SUMMARY_CHUNK_CONTENT_CHARACTERS = 60_000;
export const AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS = 32_000;
export const AI_MAX_CONTEXT_CONTENT_CHARACTERS = 100_000;
export const AI_MAX_TRUNCATED_SOURCE_KEYS = 1_000;
export const AI_MAX_CONVERSATION_EXCHANGES = 6;
export const AI_MAX_CONVERSATION_CONTENT_CHARACTERS = 12_000;
export const AI_INLINE_FORMAT_TAG_NAMES = [
  "b",
  "i",
  "u",
  "s",
  "mark",
  "code",
  "sup",
  "sub",
] as const;
export const AI_DOCUMENT_STRUCTURE_BLOCK_KINDS = [
  "section",
  "heading",
  "paragraph",
  "list",
  "list-item",
  "table",
  "table-section",
  "table-row",
  "table-cell",
  "quote",
  "code",
  "caption",
  "figure",
  "math",
  "other",
] as const;

/** @deprecated Use AI_INLINE_FORMAT_TAG_NAMES with format_selection. */
export const AI_INLINE_WRAP_TAG_NAMES = AI_INLINE_FORMAT_TAG_NAMES;
