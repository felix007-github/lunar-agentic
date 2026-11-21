import { parseNodeOperation } from './node-operations';
import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_INLINE_FORMATTING_TAG_NAMES,
  AI_MAX_EDIT_OPERATIONS,
  AI_TEXT_OFFSET_UNIT,
  type AiDocumentVersion,
  type AiEditOperation,
  type AiEditProposal,
  type AiInsertMathOperation,
  type AiUpsertSummaryOperation,
  type AiInlineFormattingTagName,
  type AiMathNodeAnchor,
  type AiMultiBlockTextRangeAnchor,
  type AiMultiTextRangeAnchor,
  type AiReplaceBlockRangeOperation,
  type AiReplaceSelectionOperation,
  type AiReplaceTextOperation,
  type AiSetMathLatexOperation,
  type AiTextRangeAnchor,
  type AiWrapSelectionOperation,
  type AiFormatSelectionOperation,
} from './protocol';
export type AiEditProtocolValidationIssueCode =
  | 'invalid-type'
  | 'invalid-value'
  | 'missing-field'
  | 'unknown-field'
  | 'duplicate-operation-id'
  | 'overlapping-operations';
export type AiEditProtocolValidationIssue = {
  code: AiEditProtocolValidationIssueCode;
  path: string;
  message: string;
};
export class AiEditProtocolError extends Error {
  public readonly issues: readonly AiEditProtocolValidationIssue[];
  constructor(issues: readonly AiEditProtocolValidationIssue[]) {
    super(issues.map((issue) => `${issue.path}: ${issue.message}`).join('; '));
    this.issues = issues;
    this.name = 'AiEditProtocolError';
  }
}
export type AiEditProposalParseResult =
  | {
      success: true;
      data: AiEditProposal;
    }
  | {
      success: false;
      error: AiEditProtocolError;
    };
type JsonObject = Record<string, unknown>;
function isJsonObject(value: unknown): value is JsonObject {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
function readObject(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
) {
  if (!isJsonObject(value)) {
    issues.push({ code: 'invalid-type', path, message: 'Expected an object.' });
    return undefined;
  }
  return value;
}
function checkFields(
  value: JsonObject,
  required: readonly string[],
  path: string,
  issues: AiEditProtocolValidationIssue[]
) {
  const allowed = new Set(required);
  required.forEach((field) => {
    if (!Object.prototype.hasOwnProperty.call(value, field)) {
      issues.push({
        code: 'missing-field',
        path: `${path}.${field}`,
        message: 'Required field is missing.',
      });
    }
  });
  Object.keys(value).forEach((field) => {
    if (!allowed.has(field)) {
      issues.push({
        code: 'unknown-field',
        path: `${path}.${field}`,
        message: 'Unknown field is not allowed.',
      });
    }
  });
}
function readString(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[],
  allowEmpty = false
) {
  if (typeof value !== 'string') {
    issues.push({ code: 'invalid-type', path, message: 'Expected a string.' });
    return '';
  }
  if (!allowEmpty && value.length === 0) {
    issues.push({
      code: 'invalid-value',
      path,
      message: 'String must not be empty.',
    });
  }
  return value;
}
function readNonNegativeInteger(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
) {
  if (!Number.isInteger(value) || (value as number) < 0) {
    issues.push({
      code: 'invalid-value',
      path,
      message: 'Expected a non-negative integer.',
    });
    return 0;
  }
  return value as number;
}
function readFormattingTags(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
): AiInlineFormattingTagName[] {
  if (!Array.isArray(value)) {
    issues.push({ code: 'invalid-type', path, message: 'Expected an array.' });
    return [];
  }
  if (value.length > AI_INLINE_FORMATTING_TAG_NAMES.length) {
    issues.push({
      code: 'invalid-value',
      path,
      message: `At most ${AI_INLINE_FORMATTING_TAG_NAMES.length} formatting tags are allowed.`,
    });
  }
  const result: AiInlineFormattingTagName[] = [];
  const seen = new Set<string>();
  value.forEach((entry, index) => {
    const entryPath = `${path}[${index}]`;
    const tagName = readString(entry, entryPath, issues);
    if (
      !AI_INLINE_FORMATTING_TAG_NAMES.includes(
        tagName as AiInlineFormattingTagName
      )
    ) {
      issues.push({
        code: 'invalid-value',
        path: entryPath,
        message: `Expected one of ${AI_INLINE_FORMATTING_TAG_NAMES.map(
          (name) => `\`${name}\``
        ).join(', ')}.`,
      });
      return;
    }
    if (seen.has(tagName)) {
      issues.push({
        code: 'invalid-value',
        path: entryPath,
        message: `Formatting tag \`${tagName}\` must be unique within the array.`,
      });
      return;
    }
    seen.add(tagName);
    result.push(tagName as AiInlineFormattingTagName);
  });
  return result;
}
function readDocumentVersion(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
): AiDocumentVersion {
  const record = readObject(value, path, issues);
  if (!record) {
    return { generation: 0, revision: 0 };
  }
  checkFields(record, ['generation', 'revision'], path, issues);
  return {
    generation: readNonNegativeInteger(
      record.generation,
      `${path}.generation`,
      issues
    ),
    revision: readNonNegativeInteger(
      record.revision,
      `${path}.revision`,
      issues
    ),
  };
}
function readTextTarget(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
): AiTextRangeAnchor {
  const record = readObject(value, path, issues);
  if (!record) {
    return { sourceKey: '', from: 0, to: 0, expectedText: '' };
  }
  checkFields(
    record,
    ['sourceKey', 'from', 'to', 'expectedText'],
    path,
    issues
  );
  const target = {
    sourceKey: readString(record.sourceKey, `${path}.sourceKey`, issues),
    from: readNonNegativeInteger(record.from, `${path}.from`, issues),
    to: readNonNegativeInteger(record.to, `${path}.to`, issues),
    expectedText: readString(
      record.expectedText,
      `${path}.expectedText`,
      issues,
      true
    ),
  };
  if (target.to < target.from) {
    issues.push({
      code: 'invalid-value',
      path,
      message: '`to` must be greater than or equal to `from`.',
    });
  }
  if (target.expectedText.length !== target.to - target.from) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.expectedText`,
      message: 'Text length must equal the UTF-16 target range length.',
    });
  }
  return target;
}
function readMultiTextTarget(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
): AiMultiTextRangeAnchor {
  const record = readObject(value, path, issues);
  if (!record) {
    return { sourceUnitKey: '', ranges: [], expectedText: '' };
  }
  checkFields(
    record,
    ['sourceUnitKey', 'ranges', 'expectedText'],
    path,
    issues
  );
  const rawRanges = record.ranges;
  if (!Array.isArray(rawRanges)) {
    issues.push({
      code: 'invalid-type',
      path: `${path}.ranges`,
      message: 'Expected an array.',
    });
  } else if (rawRanges.length < 2) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.ranges`,
      message: 'A multi-text target must contain at least two ranges.',
    });
  } else if (rawRanges.length > AI_MAX_EDIT_OPERATIONS) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.ranges`,
      message: `A multi-text target cannot contain more than ${AI_MAX_EDIT_OPERATIONS} ranges.`,
    });
  }
  const ranges = Array.isArray(rawRanges)
    ? rawRanges.map((range, index) =>
        readTextTarget(range, `${path}.ranges[${index}]`, issues)
      )
    : [];
  const expectedText = readString(
    record.expectedText,
    `${path}.expectedText`,
    issues,
    true
  );
  return {
    sourceUnitKey: readString(
      record.sourceUnitKey,
      `${path}.sourceUnitKey`,
      issues
    ),
    ranges,
    expectedText,
  };
}
function readMultiBlockTextTarget(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
): AiMultiBlockTextRangeAnchor {
  const record = readObject(value, path, issues);
  if (!record) {
    return {
      parentSourceKey: '',
      sourceUnitKeys: [],
      start: { sourceKey: '', from: 0, to: 0, expectedText: '' },
      end: { sourceKey: '', from: 0, to: 0, expectedText: '' },
      expectedText: '',
    };
  }
  checkFields(
    record,
    ['parentSourceKey', 'sourceUnitKeys', 'start', 'end', 'expectedText'],
    path,
    issues
  );
  const rawSourceUnitKeys = record.sourceUnitKeys;
  if (!Array.isArray(rawSourceUnitKeys)) {
    issues.push({
      code: 'invalid-type',
      path: `${path}.sourceUnitKeys`,
      message: 'Expected an array.',
    });
  } else if (rawSourceUnitKeys.length < 2) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.sourceUnitKeys`,
      message: 'A multi-block target must contain at least two SourceUnits.',
    });
  } else if (rawSourceUnitKeys.length > AI_MAX_EDIT_OPERATIONS) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.sourceUnitKeys`,
      message: `A multi-block target cannot contain more than ${AI_MAX_EDIT_OPERATIONS} SourceUnits.`,
    });
  }
  const sourceUnitKeys = Array.isArray(rawSourceUnitKeys)
    ? rawSourceUnitKeys.map((key, index) =>
        readString(key, `${path}.sourceUnitKeys[${index}]`, issues)
      )
    : [];
  if (new Set(sourceUnitKeys).size !== sourceUnitKeys.length) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.sourceUnitKeys`,
      message: 'SourceUnit keys must be unique.',
    });
  }
  return {
    parentSourceKey: readString(
      record.parentSourceKey,
      `${path}.parentSourceKey`,
      issues
    ),
    sourceUnitKeys,
    start: readTextTarget(record.start, `${path}.start`, issues),
    end: readTextTarget(record.end, `${path}.end`, issues),
    expectedText: readString(
      record.expectedText,
      `${path}.expectedText`,
      issues,
      true
    ),
  };
}
function readMathTarget(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
): AiMathNodeAnchor {
  const record = readObject(value, path, issues);
  if (!record) {
    return {
      sourceKey: '',
      expectedTagName: 'span',
      expectedDisplay: 'inline',
      expectedLatex: '',
    };
  }
  checkFields(
    record,
    ['sourceKey', 'expectedTagName', 'expectedDisplay', 'expectedLatex'],
    path,
    issues
  );
  const expectedTagName = readString(
    record.expectedTagName,
    `${path}.expectedTagName`,
    issues
  );
  const expectedDisplay = readString(
    record.expectedDisplay,
    `${path}.expectedDisplay`,
    issues
  );
  if (expectedTagName !== 'span' && expectedTagName !== 'p') {
    issues.push({
      code: 'invalid-value',
      path: `${path}.expectedTagName`,
      message: 'Expected `span` or `p`.',
    });
  }
  if (expectedDisplay !== 'inline' && expectedDisplay !== 'block') {
    issues.push({
      code: 'invalid-value',
      path: `${path}.expectedDisplay`,
      message: 'Expected `inline` or `block`.',
    });
  }
  if (
    (expectedDisplay === 'inline' && expectedTagName !== 'span') ||
    (expectedDisplay === 'block' && expectedTagName !== 'p')
  ) {
    issues.push({
      code: 'invalid-value',
      path,
      message: 'Math display and element tag do not match.',
    });
  }
  return {
    sourceKey: readString(record.sourceKey, `${path}.sourceKey`, issues),
    expectedTagName: expectedTagName === 'p' ? 'p' : 'span',
    expectedDisplay: expectedDisplay === 'block' ? 'block' : 'inline',
    expectedLatex: readString(
      record.expectedLatex,
      `${path}.expectedLatex`,
      issues,
      true
    ),
  };
}
function readMathInsertionTarget(
  value: unknown,
  path: string,
  issues: AiEditProtocolValidationIssue[]
): AiInsertMathOperation['target'] {
  const record = readObject(value, path, issues);
  if (!record) {
    return {
      anchor: { sourceKey: '', from: 0, to: 0, expectedText: '' },
      placement: 'before',
      display: 'inline',
    };
  }
  checkFields(record, ['anchor', 'placement', 'display'], path, issues);
  const placement = readString(record.placement, `${path}.placement`, issues);
  const display = readString(record.display, `${path}.display`, issues);
  if (placement !== 'before' && placement !== 'after') {
    issues.push({
      code: 'invalid-value',
      path: `${path}.placement`,
      message: 'Expected `before` or `after`.',
    });
  }
  if (display !== 'inline') {
    issues.push({
      code: 'invalid-value',
      path: `${path}.display`,
      message: 'Only inline formula insertion is supported.',
    });
  }
  return {
    anchor: readTextTarget(record.anchor, `${path}.anchor`, issues),
    placement: placement === 'after' ? 'after' : 'before',
    display: 'inline',
  };
}
function readOperation(
  value: unknown,
  index: number,
  issues: AiEditProtocolValidationIssue[]
): AiEditOperation {
  const path = `$.operations[${index}]`;
  const record = readObject(value, path, issues);
  if (!record) {
    return {
      operationId: '',
      type: 'replace_text',
      target: { sourceKey: '', from: 0, to: 0, expectedText: '' },
      value: '',
    };
  }
  const type = readString(record.type, `${path}.type`, issues);
  if (type === 'edit_node') {
    try {
      return parseNodeOperation(record);
    } catch (error) {
      issues.push({ code: 'invalid-value', path, message: error instanceof Error ? error.message : 'Invalid node operation.' });
      return { operationId: '', type: 'edit_node', action: 'delete', target: { sourceKey: '', parentSourceKey: '', expectedTagName: '' } };
    }
  }
  checkFields(
    record,
    type === 'upsert_summary'
      ? ['operationId', 'type', 'templateId', 'value']
      : type === 'wrap_selection'
      ? ['operationId', 'type', 'target', 'tagName']
      : type === 'format_selection'
      ? ['operationId', 'type', 'target', 'addTags', 'removeTags']
      : ['operationId', 'type', 'target', 'value'],
    path,
    issues
  );
  if (
    type !== 'replace_text' &&
    type !== 'wrap_selection' &&
    type !== 'format_selection' &&
    type !== 'replace_selection' &&
    type !== 'replace_block_range' &&
    type !== 'set_math_latex' &&
    type !== 'insert_math' &&
    type !== 'upsert_summary'
  ) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.type`,
      message: 'Expected a supported Lunar AI edit operation.',
    });
  }
  if (type === 'wrap_selection') {
    const tagName = readString(record.tagName, `${path}.tagName`, issues);
    const supportedTagName = AI_INLINE_FORMATTING_TAG_NAMES.includes(
      tagName as AiInlineFormattingTagName
    );
    if (!supportedTagName) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.tagName`,
        message: `Expected one of ${AI_INLINE_FORMATTING_TAG_NAMES.map(
          (name) => `\`${name}\``
        ).join(', ')}.`,
      });
    }
    const operation = {
      operationId: readString(
        record.operationId,
        `${path}.operationId`,
        issues
      ),
      type: 'wrap_selection',
      target: readTextTarget(record.target, `${path}.target`, issues),
      tagName: supportedTagName ? (tagName as AiInlineFormattingTagName) : 'b',
    } satisfies AiWrapSelectionOperation;
    if (operation.target.from === operation.target.to) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.target`,
        message: 'A formatting target must be a non-empty text range.',
      });
    }
    return operation;
  }
  if (type === 'format_selection') {
    const addTags = readFormattingTags(
      record.addTags,
      `${path}.addTags`,
      issues
    );
    const removeTags = readFormattingTags(
      record.removeTags,
      `${path}.removeTags`,
      issues
    );
    if (addTags.length + removeTags.length === 0) {
      issues.push({
        code: 'invalid-value',
        path,
        message: 'At least one formatting tag must be added or removed.',
      });
    }
    const removeTagSet = new Set(removeTags);
    addTags.forEach((tagName, tagIndex) => {
      if (removeTagSet.has(tagName)) {
        issues.push({
          code: 'invalid-value',
          path: `${path}.addTags[${tagIndex}]`,
          message: `Formatting tag \`${tagName}\` cannot be both added and removed.`,
        });
      }
    });
    if (addTags.includes('sup') && addTags.includes('sub')) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.addTags`,
        message: '`sup` and `sub` cannot be added at the same time.',
      });
    }
    const operation = {
      operationId: readString(
        record.operationId,
        `${path}.operationId`,
        issues
      ),
      type: 'format_selection',
      target: readTextTarget(record.target, `${path}.target`, issues),
      addTags,
      removeTags,
    } satisfies AiFormatSelectionOperation;
    if (operation.target.from === operation.target.to) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.target`,
        message: 'A formatting target must be a non-empty text range.',
      });
    }
    return operation;
  }
  if (type === 'replace_selection') {
    const operation = {
      operationId: readString(
        record.operationId,
        `${path}.operationId`,
        issues
      ),
      type: 'replace_selection',
      target: readMultiTextTarget(record.target, `${path}.target`, issues),
      value: readString(record.value, `${path}.value`, issues, true),
    } satisfies AiReplaceSelectionOperation;
    if (operation.value === operation.target.expectedText) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.value`,
        message: 'Replacement value must differ from expectedText.',
      });
    }
    return operation;
  }
  if (type === 'replace_block_range') {
    const operation = {
      operationId: readString(
        record.operationId,
        `${path}.operationId`,
        issues
      ),
      type: 'replace_block_range',
      target: readMultiBlockTextTarget(record.target, `${path}.target`, issues),
      value: readString(record.value, `${path}.value`, issues, true),
    } satisfies AiReplaceBlockRangeOperation;
    if (/[\r\n]/.test(operation.value)) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.value`,
        message:
          'A block-range replacement must be one paragraph without CR/LF.',
      });
    }
    if (operation.value === operation.target.expectedText) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.value`,
        message: 'Replacement value must differ from expectedText.',
      });
    }
    return operation;
  }
  if (type === 'set_math_latex') {
    const operation = {
      operationId: readString(
        record.operationId,
        `${path}.operationId`,
        issues
      ),
      type: 'set_math_latex',
      target: readMathTarget(record.target, `${path}.target`, issues),
      value: readString(record.value, `${path}.value`, issues, true),
    } satisfies AiSetMathLatexOperation;
    if (operation.value === operation.target.expectedLatex) {
      issues.push({
        code: 'invalid-value',
        path: `${path}.value`,
        message: 'Replacement LaTeX must differ from expectedLatex.',
      });
    }
    return operation;
  }
  if (type === 'insert_math') {
    return {
      operationId: readString(
        record.operationId,
        `${path}.operationId`,
        issues
      ),
      type: 'insert_math',
      target: readMathInsertionTarget(record.target, `${path}.target`, issues),
      value: readString(record.value, `${path}.value`, issues),
    } satisfies AiInsertMathOperation;
  }
  if (type === 'upsert_summary') {
    const valuePath = `${path}.value`;
    const summaryValue = readObject(record.value, valuePath, issues);
    const keyPointsValue = summaryValue?.keyPoints;
    if (summaryValue) {
      checkFields(
        summaryValue,
        ['title', 'overview', 'keyPoints'],
        valuePath,
        issues
      );
    }
    if (!Array.isArray(keyPointsValue)) {
      issues.push({
        code: 'invalid-type',
        path: `${valuePath}.keyPoints`,
        message: 'Expected an array.',
      });
    }
    const keyPoints = Array.isArray(keyPointsValue)
      ? keyPointsValue.map((point, pointIndex) =>
          readString(point, `${valuePath}.keyPoints[${pointIndex}]`, issues)
        )
      : [];
    const title = readString(summaryValue?.title, `${valuePath}.title`, issues);
    const overview = readString(
      summaryValue?.overview,
      `${valuePath}.overview`,
      issues
    );
    if (title.length > 200) {
      issues.push({
        code: 'invalid-value',
        path: `${valuePath}.title`,
        message: 'Summary title is too long.',
      });
    }
    if (overview.length > 4000) {
      issues.push({
        code: 'invalid-value',
        path: `${valuePath}.overview`,
        message: 'Summary overview is too long.',
      });
    }
    keyPoints.forEach((point, pointIndex) => {
      if (point.length > 1000) {
        issues.push({
          code: 'invalid-value',
          path: `${valuePath}.keyPoints[${pointIndex}]`,
          message: 'Summary key point is too long.',
        });
      }
    });
    if (keyPoints.length < 1 || keyPoints.length > 12) {
      issues.push({
        code: 'invalid-value',
        path: `${valuePath}.keyPoints`,
        message: 'A summary must contain between 1 and 12 key points.',
      });
    }
    const templateId = readString(
      record.templateId,
      `${path}.templateId`,
      issues
    );
    if (templateId !== 'document-summary-v1') {
      issues.push({
        code: 'invalid-value',
        path: `${path}.templateId`,
        message: 'Unsupported summary template.',
      });
    }
    return {
      operationId: readString(
        record.operationId,
        `${path}.operationId`,
        issues
      ),
      type: 'upsert_summary',
      templateId: 'document-summary-v1',
      value: {
        title,
        overview,
        keyPoints,
      },
    } satisfies AiUpsertSummaryOperation;
  }
  const operation = {
    operationId: readString(record.operationId, `${path}.operationId`, issues),
    type: 'replace_text',
    target: readTextTarget(record.target, `${path}.target`, issues),
    value: readString(record.value, `${path}.value`, issues, true),
  } satisfies AiReplaceTextOperation;
  if (operation.value === operation.target.expectedText) {
    issues.push({
      code: 'invalid-value',
      path: `${path}.value`,
      message: 'Replacement value must differ from expectedText.',
    });
  }
  return operation;
}
function validateOperationSet(
  operations: readonly AiEditOperation[],
  issues: AiEditProtocolValidationIssue[]
) {
  const operationIds = new Map<string, number>();
  const operationsBySourceKey = new Map<
    string,
    Array<{
      operation: AiReplaceTextOperation | AiFormatSelectionOperation;
      index: number;
    }>
  >();
  const mathOperationBySourceKey = new Map<string, number>();
  operations.forEach((operation, index) => {
    const previousIndex = operationIds.get(operation.operationId);
    if (previousIndex !== undefined) {
      issues.push({
        code: 'duplicate-operation-id',
        path: `$.operations[${index}].operationId`,
        message: `Operation id duplicates $.operations[${previousIndex}].operationId.`,
      });
    } else {
      operationIds.set(operation.operationId, index);
    }
    if (
      operation.type === 'replace_text' ||
      operation.type === 'format_selection'
    ) {
      const entries =
        operationsBySourceKey.get(operation.target.sourceKey) || [];
      entries.push({ operation, index });
      operationsBySourceKey.set(operation.target.sourceKey, entries);
    } else if (operation.type === 'set_math_latex') {
      const previousMathIndex = mathOperationBySourceKey.get(
        operation.target.sourceKey
      );
      if (previousMathIndex !== undefined) {
        issues.push({
          code: 'overlapping-operations',
          path: `$.operations[${index}].target`,
          message: `Math target duplicates $.operations[${previousMathIndex}].target.`,
        });
      } else {
        mathOperationBySourceKey.set(operation.target.sourceKey, index);
      }
    }
  });
  if (
    operations.some(
      (operation) =>
        operation.type === 'replace_selection' ||
        operation.type === 'edit_node' ||
        operation.type === 'replace_block_range' ||
        operation.type === 'insert_math' ||
        operation.type === 'upsert_summary' ||
        operation.type === 'wrap_selection'
    ) &&
    operations.length !== 1
  ) {
    issues.push({
      code: 'invalid-value',
      path: '$.operations',
      message:
        "Structural single operations must be the proposal's only operation.",
    });
  }
  if (
    operations.some((operation) => operation.type === 'format_selection') &&
    operations.some((operation) => operation.type !== 'format_selection')
  ) {
    issues.push({
      code: 'invalid-value',
      path: '$.operations',
      message:
        '`format_selection` operations may be batched only with other `format_selection` operations.',
    });
  }
  operationsBySourceKey.forEach((entries) => {
    entries.sort(
      (left, right) =>
        left.operation.target.from - right.operation.target.from ||
        left.operation.target.to - right.operation.target.to
    );
    for (let index = 1; index < entries.length; index += 1) {
      const previous = entries[index - 1];
      const current = entries[index];
      const previousTarget = previous.operation.target;
      const currentTarget = current.operation.target;
      const sameStartWithInsertion =
        currentTarget.from === previousTarget.from &&
        (currentTarget.from === currentTarget.to ||
          previousTarget.from === previousTarget.to);
      if (currentTarget.from < previousTarget.to || sameStartWithInsertion) {
        issues.push({
          code: 'overlapping-operations',
          path: `$.operations[${current.index}].target`,
          message: `Target overlaps $.operations[${previous.index}].target in the base document.`,
        });
      }
    }
  });
}
export function parseAiEditProposal(value: unknown): AiEditProposal {
  const issues: AiEditProtocolValidationIssue[] = [];
  const record = readObject(value, '$', issues);
  if (!record) {
    throw new AiEditProtocolError(issues);
  }
  checkFields(
    record,
    [
      'protocolVersion',
      'offsetUnit',
      'requestId',
      'proposalId',
      'baseVersion',
      'summary',
      'operations',
    ],
    '$',
    issues
  );
  const protocolVersion = readString(
    record.protocolVersion,
    '$.protocolVersion',
    issues
  );
  if (protocolVersion !== AI_EDIT_PROTOCOL_VERSION) {
    issues.push({
      code: 'invalid-value',
      path: '$.protocolVersion',
      message: `Expected ${AI_EDIT_PROTOCOL_VERSION}.`,
    });
  }
  const offsetUnit = readString(record.offsetUnit, '$.offsetUnit', issues);
  if (offsetUnit !== AI_TEXT_OFFSET_UNIT) {
    issues.push({
      code: 'invalid-value',
      path: '$.offsetUnit',
      message: `Expected ${AI_TEXT_OFFSET_UNIT}.`,
    });
  }
  const rawOperations = record.operations;
  if (!Array.isArray(rawOperations)) {
    issues.push({
      code: 'invalid-type',
      path: '$.operations',
      message: 'Expected an array.',
    });
  } else if (rawOperations.length === 0) {
    issues.push({
      code: 'invalid-value',
      path: '$.operations',
      message: 'A proposal must contain at least one operation.',
    });
  } else if (rawOperations.length > AI_MAX_EDIT_OPERATIONS) {
    issues.push({
      code: 'invalid-value',
      path: '$.operations',
      message: `A proposal cannot contain more than ${AI_MAX_EDIT_OPERATIONS} operations.`,
    });
  }
  const operations = Array.isArray(rawOperations)
    ? rawOperations.map((operation, index) =>
        readOperation(operation, index, issues)
      )
    : [];
  validateOperationSet(operations, issues);
  const proposal: AiEditProposal = {
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId: readString(record.requestId, '$.requestId', issues),
    proposalId: readString(record.proposalId, '$.proposalId', issues),
    baseVersion: readDocumentVersion(
      record.baseVersion,
      '$.baseVersion',
      issues
    ),
    summary: readString(record.summary, '$.summary', issues),
    operations,
  };
  if (issues.length) {
    throw new AiEditProtocolError(issues);
  }
  return proposal;
}
export function safeParseAiEditProposal(
  value: unknown
): AiEditProposalParseResult {
  try {
    return { success: true, data: parseAiEditProposal(value) };
  } catch (error) {
    if (error instanceof AiEditProtocolError) {
      return { success: false, error };
    }
    throw error;
  }
}
