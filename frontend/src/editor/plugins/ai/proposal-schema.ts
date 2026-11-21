import { AI_NODE_OPERATION_SCHEMA } from './node-operation-schema';
import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_INLINE_FORMATTING_TAG_NAMES,
  AI_MAX_EDIT_OPERATIONS,
  AI_TEXT_OFFSET_UNIT,
} from './protocol';

const textRangeSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['sourceKey', 'from', 'to', 'expectedText'],
  properties: {
    sourceKey: { type: 'string', minLength: 1 },
    from: { type: 'integer', minimum: 0 },
    to: { type: 'integer', minimum: 0 },
    expectedText: { type: 'string' },
  },
} as const;

const replaceTextOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'target', 'value'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'replace_text' },
    target: textRangeSchema,
    value: { type: 'string' },
  },
} as const;

const formattingTagsSchema = {
  type: 'array',
  uniqueItems: true,
  maxItems: AI_INLINE_FORMATTING_TAG_NAMES.length,
  items: { enum: AI_INLINE_FORMATTING_TAG_NAMES },
} as const;

const legacyWrapSelectionOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'target', 'tagName'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'wrap_selection' },
    target: {
      type: 'object',
      additionalProperties: false,
      required: ['sourceKey', 'from', 'to', 'expectedText'],
      properties: {
        sourceKey: { type: 'string', minLength: 1 },
        from: { type: 'integer', minimum: 0 },
        to: { type: 'integer', minimum: 0 },
        expectedText: { type: 'string', minLength: 1 },
      },
    },
    tagName: { enum: AI_INLINE_FORMATTING_TAG_NAMES },
  },
} as const;

const formatSelectionOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'target', 'addTags', 'removeTags'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'format_selection' },
    target: {
      type: 'object',
      additionalProperties: false,
      required: ['sourceKey', 'from', 'to', 'expectedText'],
      properties: {
        sourceKey: { type: 'string', minLength: 1 },
        from: { type: 'integer', minimum: 0 },
        to: { type: 'integer', minimum: 0 },
        expectedText: { type: 'string', minLength: 1 },
      },
    },
    addTags: formattingTagsSchema,
    removeTags: formattingTagsSchema,
  },
  anyOf: [
    { properties: { addTags: { minItems: 1 } } },
    { properties: { removeTags: { minItems: 1 } } },
  ],
  allOf: AI_INLINE_FORMATTING_TAG_NAMES.map((tagName) => ({
    if: {
      properties: { addTags: { contains: { const: tagName } } },
    },
    then: {
      properties: {
        removeTags: { not: { contains: { const: tagName } } },
      },
    },
  })),
  not: {
    properties: {
      addTags: {
        allOf: [{ contains: { const: 'sup' } }, { contains: { const: 'sub' } }],
      },
    },
  },
} as const;

const replaceSelectionOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'target', 'value'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'replace_selection' },
    target: {
      type: 'object',
      additionalProperties: false,
      required: ['sourceUnitKey', 'ranges', 'expectedText'],
      properties: {
        sourceUnitKey: { type: 'string', minLength: 1 },
        ranges: {
          type: 'array',
          minItems: 2,
          maxItems: AI_MAX_EDIT_OPERATIONS,
          items: textRangeSchema,
        },
        expectedText: { type: 'string' },
      },
    },
    value: { type: 'string' },
  },
} as const;

const replaceBlockRangeOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'target', 'value'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'replace_block_range' },
    target: {
      type: 'object',
      additionalProperties: false,
      required: [
        'parentSourceKey',
        'sourceUnitKeys',
        'start',
        'end',
        'expectedText',
      ],
      properties: {
        parentSourceKey: { type: 'string', minLength: 1 },
        sourceUnitKeys: {
          type: 'array',
          minItems: 2,
          maxItems: AI_MAX_EDIT_OPERATIONS,
          uniqueItems: true,
          items: { type: 'string', minLength: 1 },
        },
        start: textRangeSchema,
        end: textRangeSchema,
        expectedText: { type: 'string' },
      },
    },
    value: { type: 'string', pattern: '^[^\\r\\n]*$' },
  },
} as const;

const setMathLatexOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'target', 'value'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'set_math_latex' },
    target: {
      type: 'object',
      additionalProperties: false,
      required: [
        'sourceKey',
        'expectedTagName',
        'expectedDisplay',
        'expectedLatex',
      ],
      properties: {
        sourceKey: { type: 'string', minLength: 1 },
        expectedTagName: { enum: ['span', 'p'] },
        expectedDisplay: { enum: ['inline', 'block'] },
        expectedLatex: { type: 'string' },
      },
    },
    value: { type: 'string' },
  },
} as const;

const insertMathOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'target', 'value'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'insert_math' },
    target: {
      type: 'object',
      additionalProperties: false,
      required: ['anchor', 'placement', 'display'],
      properties: {
        anchor: textRangeSchema,
        placement: { enum: ['before', 'after'] },
        display: { const: 'inline' },
      },
    },
    value: { type: 'string', minLength: 1 },
  },
} as const;

const upsertSummaryOperationSchema = {
  type: 'object',
  additionalProperties: false,
  required: ['operationId', 'type', 'templateId', 'value'],
  properties: {
    operationId: { type: 'string', minLength: 1 },
    type: { const: 'upsert_summary' },
    templateId: { const: 'document-summary-v1' },
    value: {
      type: 'object',
      additionalProperties: false,
      required: ['title', 'overview', 'keyPoints'],
      properties: {
        title: { type: 'string', minLength: 1, maxLength: 200 },
        overview: { type: 'string', minLength: 1, maxLength: 4000 },
        keyPoints: {
          type: 'array',
          minItems: 1,
          maxItems: 12,
          items: { type: 'string', minLength: 1, maxLength: 1000 },
        },
      },
    },
  },
} as const;

/**
 * JSON Schema for an AI provider's structured-output configuration.
 * Cross-field rules such as expectedText length and non-overlapping ranges are
 * enforced by parseAiEditProposal after JSON decoding.
 */
export const AI_EDIT_PROPOSAL_JSON_SCHEMA = {
  $schema: 'https://json-schema.org/draft/2020-12/schema',
  title: 'Lunar AI edit proposal v1',
  type: 'object',
  additionalProperties: false,
  required: [
    'protocolVersion',
    'offsetUnit',
    'requestId',
    'proposalId',
    'baseVersion',
    'summary',
    'operations',
  ],
  properties: {
    protocolVersion: { const: AI_EDIT_PROTOCOL_VERSION },
    offsetUnit: { const: AI_TEXT_OFFSET_UNIT },
    requestId: { type: 'string', minLength: 1 },
    proposalId: { type: 'string', minLength: 1 },
    baseVersion: {
      type: 'object',
      additionalProperties: false,
      required: ['generation', 'revision'],
      properties: {
        generation: { type: 'integer', minimum: 0 },
        revision: { type: 'integer', minimum: 0 },
      },
    },
    summary: { type: 'string', minLength: 1 },
    operations: {
      type: 'array',
      minItems: 1,
      maxItems: AI_MAX_EDIT_OPERATIONS,
      items: {
        oneOf: [
          replaceTextOperationSchema,
          legacyWrapSelectionOperationSchema,
          formatSelectionOperationSchema,
          replaceSelectionOperationSchema,
          replaceBlockRangeOperationSchema,
          setMathLatexOperationSchema,
          insertMathOperationSchema,
          upsertSummaryOperationSchema,
          ...AI_NODE_OPERATION_SCHEMA.oneOf,
        ],
      },
    },
  },
} as const;
