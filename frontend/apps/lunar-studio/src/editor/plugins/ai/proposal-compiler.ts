import {
  closeHistory,
  Fragment,
  type Node as ProseMirrorNode,
  type EditorState,
  type Transaction,
  TextSelection,
  type EditorView,
} from '@mache-hangar/lunar-editor-core/pm';
import { applyLunarInlineFormattingEdit } from '@mache-hangar/lunar-editor-core/formatting';
import {
  parseLunarHtml,
  projectLunarSourceDocument,
} from '../../runtime/schema/index';
import {
  findSourceParentKey,
  isSourceParentNode,
  type SourceDocument,
  type SourceNode,
} from '@mache-hangar/lunar-editor-core/source/model';
import {
  applySourceMutationBatch,
  createReplaceTextMutation,
  createSourceMutationBatch,
  SourceMutationError,
  type ReplaceTextMutation,
  type SourceMutationBatch,
} from '@mache-hangar/lunar-editor-core/source/mutation';
import {
  findLunarSourceElementRange,
  findLunarPmTextPosition,
} from '@mache-hangar/lunar-editor-core/source/source-map';
import { getLunarSourceState } from '@mache-hangar/lunar-editor-core/source/source-map-plugin';
import {
  getSourceMutationSteps,
  SourceMutationStep,
} from '@mache-hangar/lunar-editor-core/source/source-mutation-step';
import { compileSourceUnitTransaction } from '@mache-hangar/lunar-editor-core/source/source-unit-compiler';
import { compileSourceStructuralTransaction } from '@mache-hangar/lunar-editor-core/source/structural-compiler';
import { AiEditProtocolError, parseAiEditProposal } from './proposal-validator';
import {
  type AiEditProposal,
  type AiEditRejection,
  type AiEditRejectionCode,
  type AiInsertMathOperation,
  type AiUpsertSummaryOperation,
  type AiReplaceBlockRangeOperation,
  type AiReplaceSelectionOperation,
  type AiReplaceTextOperation,
  type AiSetMathLatexOperation,
  type AiTextRangeAnchor,
  type AiWrapSelectionOperation,
  type AiFormatSelectionOperation,
} from './protocol';
import { collectAiSiblingBlockRangeUnitKeys } from './block-range';
import { createAiSummaryTemplateHtml } from './summary-template';

export const AI_EDIT_TRANSACTION_META = 'lunar-ai-edit';

export type AiEditTransactionMeta = {
  requestId: string;
  proposalId: string;
  sourceOperationId: string;
};

export type CompileAiEditProposalOptions = {
  requestId: string;
  sourceOperationId?: string;
};

export type CompiledAiEditProposal = {
  kind: 'compiled';
  proposal: AiEditProposal;
  changes: readonly AiCompiledTextChange[];
  transaction: Transaction;
  sourceMutation: SourceMutationBatch;
  sourceOperationId: string;
};

export type AiCompiledTextChange = {
  operationId: string;
  sourceKey: string;
  sourceFrom: number;
  sourceTo: number;
  /** Present when one visible change spans multiple SourceTextNodes. */
  sourceRanges?: readonly AiTextRangeAnchor[];
  before: string;
  after: string;
  contextBefore: string;
  contextAfter: string;
  pmFrom: number;
  pmTo: number;
};

export type RejectedAiEditProposal = AiEditRejection & {
  kind: 'rejected';
};

export type CompileAiEditProposalResult =
  | CompiledAiEditProposal
  | RejectedAiEditProposal;

type ResolvedTextEdit = {
  operation: AiReplaceTextOperation;
  mutation: ReplaceTextMutation;
  change: AiCompiledTextChange;
  pmFrom: number;
  pmTo: number;
};

type ResolvedMathEdit = {
  operation: AiSetMathLatexOperation;
  node: ProseMirrorNode;
  change: AiCompiledTextChange;
  pmFrom: number;
  pmTo: number;
};

const previewContextCharacters = 40;

function clearSourceKeys(node: ProseMirrorNode): ProseMirrorNode {
  if (node.isText) {
    return node;
  }
  const children: ProseMirrorNode[] = [];
  node.forEach((child) => children.push(clearSourceKeys(child)));
  const attrs = Object.prototype.hasOwnProperty.call(node.attrs, 'sourceKey')
    ? { ...node.attrs, sourceKey: null }
    : node.attrs;
  return node.type.create(attrs, Fragment.fromArray(children), node.marks);
}

function createSummaryNode(operation: AiUpsertSummaryOperation) {
  return clearSourceKeys(
    parseLunarHtml(createAiSummaryTemplateHtml(operation.value)).firstChild!
  );
}

function compileUpsertSummaryProposal(
  state: EditorState,
  proposal: AiEditProposal,
  operation: AiUpsertSummaryOperation,
  sourceOperationId: string
): CompileAiEditProposalResult {
  const sourceState = getLunarSourceState(state)!;
  const matches: Array<{ node: ProseMirrorNode; from: number; to: number }> =
    [];
  state.doc.forEach((node, offset) => {
    const attrs = node.attrs?.htmlAttrs as Record<string, unknown> | undefined;
    if (attrs?.['data-content-type'] === 'ai-summary') {
      matches.push({ node, from: offset, to: offset + node.nodeSize });
    }
  });
  if (matches.length > 1) {
    return reject(
      'unsupported-operation',
      'The document contains multiple generated summary sections.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  const summaryNode = createSummaryNode(operation);
  const existing = matches[0];
  const transaction = closeHistory(state.tr);
  let from = 0;
  let to = 0;
  let before = '';
  if (existing) {
    from = existing.from;
    to = existing.to;
    before = existing.node.textContent;
    transaction.replaceWith(from, to, summaryNode);
  } else {
    const first = state.doc.firstChild;
    if (!first) {
      return reject(
        'unsupported-operation',
        'A summary cannot be inserted into an empty document.',
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    // Replace the first block by summary + the unchanged first block so the
    // structural compiler has a stable source-backed range at document start.
    to = first.nodeSize;
    transaction.replaceWith(0, to, Fragment.fromArray([summaryNode, first]));
  }
  const compiled = compileSourceStructuralTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: sourceOperationId }
  );
  if (compiled.kind !== 'compiled') {
    return reject('source-mutation-failed', compiled.message, {
      proposalId: proposal.proposalId,
      operationId: operation.operationId,
    });
  }
  const sourceStep = getSourceMutationSteps(compiled.transaction.steps).at(-1);
  if (!sourceStep) {
    return reject(
      'source-mutation-failed',
      'The summary compiler did not produce a source mutation.',
      {
        proposalId: proposal.proposalId,
        operationId: operation.operationId,
      }
    );
  }
  compiled.transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);
  return {
    kind: 'compiled',
    proposal,
    changes: [
      {
        operationId: operation.operationId,
        sourceKey:
          existing?.node.attrs?.sourceKey || sourceState.document.rootKey,
        sourceFrom: 0,
        sourceTo: 0,
        before,
        after: [
          operation.value.title,
          operation.value.overview,
          ...operation.value.keyPoints.map((point) => `• ${point}`),
        ].join('\n'),
        contextBefore: '',
        contextAfter: state.doc.textBetween(
          0,
          Math.min(40, state.doc.content.size),
          '',
          ''
        ),
        pmFrom: from,
        pmTo: existing ? to : 0,
      },
    ],
    transaction: compiled.transaction,
    sourceMutation: sourceStep.forward,
    sourceOperationId,
  };
}
function takeCodePointsBefore(value: string, offset: number) {
  return Array.from(value.slice(0, offset))
    .slice(-previewContextCharacters)
    .join('');
}

function takeCodePointsAfter(value: string, offset: number) {
  return Array.from(value.slice(offset))
    .slice(0, previewContextCharacters)
    .join('');
}

function reject(
  code: AiEditRejectionCode,
  message: string,
  details: Partial<AiEditRejection> = {}
): RejectedAiEditProposal {
  return { kind: 'rejected', code, message, ...details };
}

function parseProposal(
  value: unknown
): AiEditProposal | RejectedAiEditProposal {
  try {
    return parseAiEditProposal(value);
  } catch (error) {
    if (error instanceof AiEditProtocolError) {
      const unsupportedVersion = error.issues.some(
        (issue) => issue.path === '$.protocolVersion'
      );
      return reject(
        unsupportedVersion
          ? 'unsupported-protocol-version'
          : 'invalid-proposal',
        error.message
      );
    }
    throw error;
  }
}

function validatePmRanges(
  edits: ReadonlyArray<{
    operation: { operationId: string };
    pmFrom: number;
    pmTo: number;
  }>
) {
  const sorted = [...edits].sort(
    (left, right) => left.pmFrom - right.pmFrom || left.pmTo - right.pmTo
  );
  for (let index = 1; index < sorted.length; index += 1) {
    const previous = sorted[index - 1];
    const current = sorted[index];
    const sameStartWithInsertion =
      current.pmFrom === previous.pmFrom &&
      (current.pmFrom === current.pmTo || previous.pmFrom === previous.pmTo);
    if (current.pmFrom < previous.pmTo || sameStartWithInsertion) {
      return reject(
        'overlapping-operations',
        `AI operations ${previous.operation.operationId} and ${current.operation.operationId} overlap in ProseMirror.`,
        { operationId: current.operation.operationId }
      );
    }
  }
  return undefined;
}

function collectSourceTextNodesInOrder(
  document: SourceDocument,
  rootKey: string
) {
  const textNodes: Array<Extract<SourceNode, { kind: 'text' }>> = [];
  const visited = new Set<string>();
  const visit = (key: string) => {
    if (visited.has(key)) {
      return;
    }
    visited.add(key);
    const node = document.nodes.get(key);
    if (!node) {
      return;
    }
    if (node.kind === 'text') {
      textNodes.push(node);
      return;
    }
    if (isSourceParentNode(node)) {
      node.childKeys.forEach(visit);
    }
  };
  visit(rootKey);
  return textNodes;
}

function isSourceDescendantOf(
  document: SourceDocument,
  sourceKey: string,
  ancestorKey: string
) {
  let key: string | undefined = sourceKey;
  while (key) {
    if (key === ancestorKey) {
      return true;
    }
    key = findSourceParentKey(document, key);
  }
  return false;
}

function validateSiblingBlockRangeUnitKeys(
  state: EditorState,
  document: SourceDocument,
  parentSourceKey: string,
  requestedUnitKeys: readonly string[]
) {
  const firstKey = requestedUnitKeys[0];
  const lastKey = requestedUnitKeys.at(-1);
  if (!firstKey || !lastKey) {
    return undefined;
  }
  const sourceMap = getLunarSourceState(state)!.sourceMap;
  const actualUnitKeys = collectAiSiblingBlockRangeUnitKeys(
    state,
    document,
    sourceMap,
    parentSourceKey,
    firstKey,
    lastKey
  );
  if (!actualUnitKeys) {
    return undefined;
  }
  return actualUnitKeys.length === requestedUnitKeys.length &&
    actualUnitKeys.every((key, index) => key === requestedUnitKeys[index])
    ? actualUnitKeys
    : undefined;
}

function compileReplaceBlockRangeProposal(
  state: EditorState,
  proposal: AiEditProposal,
  operation: AiReplaceBlockRangeOperation,
  sourceOperationId: string
): CompileAiEditProposalResult {
  const sourceState = getLunarSourceState(state)!;
  const target = operation.target;
  const unitKeys = validateSiblingBlockRangeUnitKeys(
    state,
    sourceState.document,
    target.parentSourceKey,
    target.sourceUnitKeys
  );
  if (!unitKeys) {
    return reject(
      'invalid-target-range',
      'The requested SourceUnits are not one supported sibling text-block range.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  const firstUnitKey = unitKeys[0]!;
  const lastUnitKey = unitKeys.at(-1)!;
  const startNode = sourceState.document.nodes.get(target.start.sourceKey);
  const endNode = sourceState.document.nodes.get(target.end.sourceKey);
  if (!startNode || !endNode) {
    return reject(
      'target-not-found',
      'A boundary SourceTextNode for the block range was not found.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (startNode.kind !== 'text' || endNode.kind !== 'text') {
    return reject(
      'target-not-text',
      'Block-range boundary anchors must target SourceTextNodes.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (
    target.start.from > target.start.to ||
    target.start.to !== startNode.value.length ||
    target.end.from !== 0 ||
    target.end.to > endNode.value.length ||
    startNode.value.slice(target.start.from, target.start.to) !==
      target.start.expectedText ||
    endNode.value.slice(target.end.from, target.end.to) !==
      target.end.expectedText
  ) {
    return reject(
      'expected-text-mismatch',
      'The block-range boundary source slices no longer match the proposal.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (
    !isSourceDescendantOf(sourceState.document, startNode.key, firstUnitKey) ||
    !isSourceDescendantOf(sourceState.document, endNode.key, lastUnitKey)
  ) {
    return reject(
      'invalid-target-range',
      'The boundary text anchors are outside the declared first or last SourceUnit.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const pmFrom = findLunarPmTextPosition(
    sourceState.sourceMap,
    startNode.key,
    target.start.from,
    1
  );
  const pmTo = findLunarPmTextPosition(
    sourceState.sourceMap,
    endNode.key,
    target.end.to,
    -1
  );
  if (
    pmFrom === undefined ||
    pmTo === undefined ||
    pmFrom >= pmTo ||
    state.doc.textBetween(pmFrom, pmTo, '\n', '') !== target.expectedText
  ) {
    return reject(
      'target-unmapped',
      'The block range no longer maps to the declared visible ProseMirror text.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  const firstUnitRange = findLunarSourceElementRange(
    sourceState.sourceMap,
    firstUnitKey
  );
  const lastUnitRange = findLunarSourceElementRange(
    sourceState.sourceMap,
    lastUnitKey
  );
  if (
    !firstUnitRange ||
    !lastUnitRange ||
    pmFrom < firstUnitRange.pmFrom ||
    pmFrom > firstUnitRange.pmTo ||
    pmTo < lastUnitRange.pmFrom ||
    pmTo > lastUnitRange.pmTo
  ) {
    return reject(
      'target-unmapped',
      'The ProseMirror boundary positions are outside the declared SourceUnits.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const transaction = closeHistory(state.tr).insertText(
    operation.value,
    pmFrom,
    pmTo
  );
  const compiled = compileSourceStructuralTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: sourceOperationId }
  );
  if (compiled.kind !== 'compiled') {
    return reject('source-mutation-failed', compiled.message, {
      proposalId: proposal.proposalId,
      operationId: operation.operationId,
    });
  }
  const sourceStep = getSourceMutationSteps(compiled.transaction.steps).at(-1);
  if (!sourceStep) {
    return reject(
      'source-mutation-failed',
      'The structural compiler did not produce a SourceMutationStep.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  compiled.transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);

  return {
    kind: 'compiled',
    proposal,
    changes: [
      {
        operationId: operation.operationId,
        sourceKey: target.parentSourceKey,
        sourceFrom: target.start.from,
        sourceTo: target.end.to,
        sourceRanges: [target.start, target.end],
        before: target.expectedText,
        after: operation.value,
        contextBefore: state.doc.textBetween(
          Math.max(0, pmFrom - previewContextCharacters),
          pmFrom,
          '',
          ''
        ),
        contextAfter: state.doc.textBetween(
          pmTo,
          Math.min(state.doc.content.size, pmTo + previewContextCharacters),
          '',
          ''
        ),
        pmFrom,
        pmTo,
      },
    ],
    transaction: compiled.transaction,
    sourceMutation: sourceStep.forward,
    sourceOperationId,
  };
}

function compileReplaceSelectionProposal(
  state: EditorState,
  proposal: AiEditProposal,
  operation: AiReplaceSelectionOperation,
  sourceOperationId: string
): CompileAiEditProposalResult {
  const sourceState = getLunarSourceState(state)!;
  const sourceUnit = sourceState.document.nodes.get(
    operation.target.sourceUnitKey
  );
  if (!sourceUnit) {
    return reject(
      'target-not-found',
      `SourceUnit ${operation.target.sourceUnitKey} was not found.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (sourceUnit.kind !== 'element') {
    return reject(
      'invalid-target-range',
      `SourceUnit ${operation.target.sourceUnitKey} is not an element.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const sourceUnitTextNodes = collectSourceTextNodesInOrder(
    sourceState.document,
    sourceUnit.key
  );
  for (const range of operation.target.ranges) {
    const node = sourceState.document.nodes.get(range.sourceKey);
    if (!node) {
      return reject(
        'target-not-found',
        `Source node ${range.sourceKey} was not found.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    if (node.kind !== 'text') {
      return reject(
        'target-not-text',
        `Source node ${range.sourceKey} is not text.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    if (range.from > range.to || range.to > node.value.length) {
      return reject(
        'invalid-target-range',
        `Source range ${range.from}:${range.to} is invalid for text node ${node.key}.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    if (node.value.slice(range.from, range.to) !== range.expectedText) {
      return reject(
        'expected-text-mismatch',
        `Source text ${node.key} no longer matches the AI proposal.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
  }

  const firstRange = operation.target.ranges[0];
  const lastRange = operation.target.ranges[operation.target.ranges.length - 1];
  const firstTextIndex = firstRange
    ? sourceUnitTextNodes.findIndex((node) => node.key === firstRange.sourceKey)
    : -1;
  const lastTextIndex = lastRange
    ? sourceUnitTextNodes.findIndex((node) => node.key === lastRange.sourceKey)
    : -1;
  const coveredTextNodes =
    firstTextIndex >= 0 && lastTextIndex >= firstTextIndex
      ? sourceUnitTextNodes.slice(firstTextIndex, lastTextIndex + 1)
      : [];
  if (
    !firstRange ||
    !lastRange ||
    coveredTextNodes.length !== operation.target.ranges.length ||
    coveredTextNodes.some(
      (node, index) => node.key !== operation.target.ranges[index]?.sourceKey
    ) ||
    operation.target.ranges.some(
      (range, index) =>
        (index > 0 && range.from !== 0) ||
        (index < operation.target.ranges.length - 1 &&
          range.to !== coveredTextNodes[index]?.value.length)
    )
  ) {
    return reject(
      'invalid-target-range',
      'The source ranges do not form one contiguous text interval inside the SourceUnit.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const pmFrom = findLunarPmTextPosition(
    sourceState.sourceMap,
    firstRange.sourceKey,
    firstRange.from,
    1
  );
  const pmTo = findLunarPmTextPosition(
    sourceState.sourceMap,
    lastRange.sourceKey,
    lastRange.to,
    -1
  );
  if (
    pmFrom === undefined ||
    pmTo === undefined ||
    pmFrom > pmTo ||
    state.doc.textBetween(pmFrom, pmTo, '', '') !==
      operation.target.expectedText
  ) {
    return reject(
      'target-unmapped',
      'The SourceUnit range no longer maps to the selected ProseMirror text.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const sourceUnitRange = findLunarSourceElementRange(
    sourceState.sourceMap,
    sourceUnit.key
  );
  if (
    !sourceUnitRange ||
    pmFrom < sourceUnitRange.pmFrom ||
    pmTo > sourceUnitRange.pmTo
  ) {
    return reject(
      'target-unmapped',
      `The selected text is not mapped inside SourceUnit ${sourceUnit.key}.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const transaction = closeHistory(state.tr).insertText(
    operation.value,
    pmFrom,
    pmTo
  );
  const compiled = compileSourceUnitTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: sourceOperationId }
  );
  if (compiled.kind !== 'compiled') {
    return reject('source-mutation-failed', compiled.message, {
      proposalId: proposal.proposalId,
      operationId: operation.operationId,
    });
  }
  const sourceStep = getSourceMutationSteps(compiled.transaction.steps).at(-1);
  if (!sourceStep) {
    return reject(
      'source-mutation-failed',
      'The SourceUnit compiler did not produce a SourceMutationStep.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  compiled.transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);

  return {
    kind: 'compiled',
    proposal,
    changes: [
      {
        operationId: operation.operationId,
        sourceKey: sourceUnit.key,
        sourceFrom: firstRange.from,
        sourceTo: lastRange.to,
        sourceRanges: operation.target.ranges,
        before: operation.target.expectedText,
        after: operation.value,
        contextBefore: state.doc.textBetween(
          Math.max(0, pmFrom - previewContextCharacters),
          pmFrom,
          '',
          ''
        ),
        contextAfter: state.doc.textBetween(
          pmTo,
          Math.min(state.doc.content.size, pmTo + previewContextCharacters),
          '',
          ''
        ),
        pmFrom,
        pmTo,
      },
    ],
    transaction: compiled.transaction,
    sourceMutation: sourceStep.forward,
    sourceOperationId,
  };
}

type ResolvedFormatEdit = {
  kind: 'resolved';
  operation: AiFormatSelectionOperation;
  change: AiCompiledTextChange;
  pmFrom: number;
  pmTo: number;
};

function resolveFormatSelectionOperation(
  state: EditorState,
  proposal: AiEditProposal,
  operation: AiFormatSelectionOperation
): ResolvedFormatEdit | RejectedAiEditProposal {
  const sourceState = getLunarSourceState(state)!;
  const target = operation.target;
  const node = sourceState.document.nodes.get(target.sourceKey);
  if (!node) {
    return reject(
      'target-not-found',
      `Source node ${target.sourceKey} was not found.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (node.kind !== 'text') {
    return reject(
      'target-not-text',
      `Source node ${target.sourceKey} is not text.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (target.from >= target.to || target.to > node.value.length) {
    return reject(
      'invalid-target-range',
      `Source range ${target.from}:${target.to} is not a non-empty text range in node ${node.key}.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (node.value.slice(target.from, target.to) !== target.expectedText) {
    return reject(
      'expected-text-mismatch',
      `Source text ${node.key} no longer matches the AI proposal.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const pmFrom = findLunarPmTextPosition(
    sourceState.sourceMap,
    node.key,
    target.from,
    1
  );
  const pmTo = findLunarPmTextPosition(
    sourceState.sourceMap,
    node.key,
    target.to,
    -1
  );
  if (
    pmFrom === undefined ||
    pmTo === undefined ||
    pmFrom >= pmTo ||
    state.doc.textBetween(pmFrom, pmTo, '', '') !== target.expectedText
  ) {
    return reject(
      'target-unmapped',
      `Source range ${node.key}:${target.from}-${target.to} has no exact ProseMirror mapping.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  return {
    kind: 'resolved',
    operation,
    change: {
      operationId: operation.operationId,
      sourceKey: node.key,
      sourceFrom: target.from,
      sourceTo: target.to,
      before: target.expectedText,
      after: target.expectedText,
      contextBefore: takeCodePointsBefore(node.value, target.from),
      contextAfter: takeCodePointsAfter(node.value, target.to),
      pmFrom,
      pmTo,
    },
    pmFrom,
    pmTo,
  };
}

function applyFormatSelectionOperation(
  state: EditorState,
  proposal: AiEditProposal,
  edit: ResolvedFormatEdit,
  transaction: Transaction
):
  | {
      kind: 'applied';
      selectionFrom: number;
      selectionTo: number;
    }
  | RejectedAiEditProposal {
  const operation = edit.operation;
  const target = operation.target;
  const { pmFrom, pmTo } = edit;
  const result = applyLunarInlineFormattingEdit(state, transaction, {
    from: pmFrom,
    to: pmTo,
    expectedText: target.expectedText,
    addTags: operation.addTags,
    removeTags: operation.removeTags,
  });
  return result.kind === 'applied'
    ? result
    : reject(result.code, result.message, {
        proposalId: proposal.proposalId,
        operationId: operation.operationId,
      });
}

function compileFormatSelectionProposal(
  state: EditorState,
  proposal: AiEditProposal,
  operations: readonly AiFormatSelectionOperation[],
  sourceOperationId: string
): CompileAiEditProposalResult {
  const sourceState = getLunarSourceState(state)!;
  const edits: ResolvedFormatEdit[] = [];
  for (const operation of operations) {
    const resolved = resolveFormatSelectionOperation(
      state,
      proposal,
      operation
    );
    if (resolved.kind !== 'resolved') {
      return resolved;
    }
    edits.push(resolved);
  }

  const pmRangeFailure = validatePmRanges(edits);
  if (pmRangeFailure) {
    return pmRangeFailure;
  }

  const descendingEdits = [...edits].sort(
    (left, right) => right.pmFrom - left.pmFrom || right.pmTo - left.pmTo
  );
  const transaction = closeHistory(state.tr);
  let singleSelection: { from: number; to: number } | undefined;
  for (const edit of descendingEdits) {
    const applied = applyFormatSelectionOperation(
      state,
      proposal,
      edit,
      transaction
    );
    if (applied.kind !== 'applied') {
      return applied;
    }
    if (operations.length === 1) {
      singleSelection = {
        from: applied.selectionFrom,
        to: applied.selectionTo,
      };
    }
  }
  if (singleSelection) {
    transaction.setSelection(
      TextSelection.create(
        transaction.doc,
        singleSelection.from,
        singleSelection.to
      )
    );
  }

  const sourceUnitCompiled = compileSourceUnitTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: sourceOperationId }
  );
  const compiled =
    sourceUnitCompiled.kind === 'compiled'
      ? sourceUnitCompiled
      : compileSourceStructuralTransaction(
          transaction,
          sourceState.document,
          sourceState.sourceMap,
          { operationId: sourceOperationId }
        );
  if (compiled.kind !== 'compiled') {
    return reject('source-mutation-failed', compiled.message, {
      proposalId: proposal.proposalId,
    });
  }
  const sourceStep = getSourceMutationSteps(compiled.transaction.steps).at(-1);
  if (!sourceStep) {
    return reject(
      'source-mutation-failed',
      'The source compiler did not produce a SourceMutationStep for the formatting changes.',
      { proposalId: proposal.proposalId }
    );
  }

  compiled.transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);

  return {
    kind: 'compiled',
    proposal,
    changes: edits.map((edit) => edit.change),
    transaction: compiled.transaction,
    sourceMutation: sourceStep.forward,
    sourceOperationId,
  };
}

function compileSetMathLatexProposal(
  state: EditorState,
  proposal: AiEditProposal,
  operation: AiSetMathLatexOperation,
  sourceOperationId: string
): CompileAiEditProposalResult {
  const sourceState = getLunarSourceState(state)!;
  const target = operation.target;
  const sourceNode = sourceState.document.nodes.get(target.sourceKey);
  if (!sourceNode) {
    return reject(
      'target-not-found',
      `Math source node ${target.sourceKey} was not found.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (sourceNode.kind !== 'element') {
    return reject(
      'invalid-target-range',
      `Math source node ${target.sourceKey} is not an element.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  const attributes = new Map(
    sourceNode.attributes.map((attribute) => [attribute.name, attribute.value])
  );
  if (
    sourceNode.tagName !== target.expectedTagName ||
    attributes.get('data-type') !== 'math' ||
    attributes.get('data-display') !== target.expectedDisplay ||
    (attributes.get('data-latex') || '') !== target.expectedLatex
  ) {
    return reject(
      'expected-text-mismatch',
      `Math source node ${target.sourceKey} no longer matches the AI proposal.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const elementRange = findLunarSourceElementRange(
    sourceState.sourceMap,
    target.sourceKey
  );
  const pmNode = elementRange
    ? state.doc.nodeAt(elementRange.pmFrom)
    : undefined;
  const expectedNodeType =
    target.expectedDisplay === 'inline' ? 'math_inline' : 'math_block';
  if (
    !elementRange ||
    !pmNode ||
    elementRange.nodeType !== expectedNodeType ||
    pmNode.type.name !== expectedNodeType ||
    pmNode.attrs.sourceKey !== target.sourceKey ||
    pmNode.attrs.latex !== target.expectedLatex
  ) {
    return reject(
      'target-unmapped',
      `Math source node ${target.sourceKey} has no matching ProseMirror node.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const transaction = closeHistory(state.tr).setNodeMarkup(
    elementRange.pmFrom,
    undefined,
    { ...pmNode.attrs, latex: operation.value },
    pmNode.marks
  );
  const compiled = compileSourceUnitTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: sourceOperationId }
  );
  if (compiled.kind !== 'compiled') {
    return reject('source-mutation-failed', compiled.message, {
      proposalId: proposal.proposalId,
      operationId: operation.operationId,
    });
  }
  const sourceStep = getSourceMutationSteps(compiled.transaction.steps).at(-1);
  if (!sourceStep) {
    return reject(
      'source-mutation-failed',
      'The SourceUnit compiler did not produce a SourceMutationStep for the math update.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  compiled.transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);

  return {
    kind: 'compiled',
    proposal,
    changes: [
      {
        operationId: operation.operationId,
        sourceKey: target.sourceKey,
        sourceFrom: 0,
        sourceTo: target.expectedLatex.length,
        before: target.expectedLatex,
        after: operation.value,
        contextBefore: state.doc.textBetween(
          Math.max(0, elementRange.pmFrom - previewContextCharacters),
          elementRange.pmFrom,
          '',
          ''
        ),
        contextAfter: state.doc.textBetween(
          elementRange.pmTo,
          Math.min(
            state.doc.content.size,
            elementRange.pmTo + previewContextCharacters
          ),
          '',
          ''
        ),
        pmFrom: elementRange.pmFrom,
        pmTo: elementRange.pmTo,
      },
    ],
    transaction: compiled.transaction,
    sourceMutation: sourceStep.forward,
    sourceOperationId,
  };
}

function compileInsertMathProposal(
  state: EditorState,
  proposal: AiEditProposal,
  operation: AiInsertMathOperation,
  sourceOperationId: string
): CompileAiEditProposalResult {
  const sourceState = getLunarSourceState(state)!;
  const anchor = operation.target.anchor;
  const sourceNode = sourceState.document.nodes.get(anchor.sourceKey);
  if (!sourceNode) {
    return reject(
      'target-not-found',
      `Formula insertion anchor ${anchor.sourceKey} was not found.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (sourceNode.kind !== 'text') {
    return reject(
      'target-not-text',
      `Formula insertion anchor ${anchor.sourceKey} is not text.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (anchor.from >= anchor.to || anchor.to > sourceNode.value.length) {
    return reject(
      'invalid-target-range',
      `Formula insertion anchor ${anchor.from}:${anchor.to} is not a non-empty text selection.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  if (sourceNode.value.slice(anchor.from, anchor.to) !== anchor.expectedText) {
    return reject(
      'expected-text-mismatch',
      `Formula insertion anchor ${anchor.sourceKey} no longer matches the AI proposal.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const pmFrom = findLunarPmTextPosition(
    sourceState.sourceMap,
    anchor.sourceKey,
    anchor.from,
    1
  );
  const pmTo = findLunarPmTextPosition(
    sourceState.sourceMap,
    anchor.sourceKey,
    anchor.to,
    -1
  );
  if (
    pmFrom === undefined ||
    pmTo === undefined ||
    pmFrom >= pmTo ||
    state.doc.textBetween(pmFrom, pmTo, '', '') !== anchor.expectedText
  ) {
    return reject(
      'target-unmapped',
      `Formula insertion anchor ${anchor.sourceKey} has no exact ProseMirror mapping.`,
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const insertionPosition =
    operation.target.placement === 'before' ? pmFrom : pmTo;
  const sourceOffset =
    operation.target.placement === 'before' ? anchor.from : anchor.to;
  const mathInline = state.schema.nodes.math_inline;
  if (!mathInline) {
    return reject(
      'unsupported-operation',
      'The editor schema does not support inline formula nodes.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }

  const transaction = closeHistory(state.tr).replaceWith(
    insertionPosition,
    insertionPosition,
    mathInline.create({
      htmlAttrs: {},
      latex: operation.value,
      sourceKey: null,
    })
  );
  const compiled = compileSourceUnitTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: sourceOperationId }
  );
  if (compiled.kind !== 'compiled') {
    return reject('source-mutation-failed', compiled.message, {
      proposalId: proposal.proposalId,
      operationId: operation.operationId,
    });
  }
  const sourceStep = getSourceMutationSteps(compiled.transaction.steps).at(-1);
  if (!sourceStep) {
    return reject(
      'source-mutation-failed',
      'The SourceUnit compiler did not produce a SourceMutationStep for the formula insertion.',
      { proposalId: proposal.proposalId, operationId: operation.operationId }
    );
  }
  compiled.transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);

  return {
    kind: 'compiled',
    proposal,
    changes: [
      {
        operationId: operation.operationId,
        sourceKey: anchor.sourceKey,
        sourceFrom: sourceOffset,
        sourceTo: sourceOffset,
        before: '',
        after: operation.value,
        contextBefore: state.doc.textBetween(
          Math.max(0, insertionPosition - previewContextCharacters),
          insertionPosition,
          '',
          ''
        ),
        contextAfter: state.doc.textBetween(
          insertionPosition,
          Math.min(
            state.doc.content.size,
            insertionPosition + previewContextCharacters
          ),
          '',
          ''
        ),
        pmFrom: insertionPosition,
        pmTo: insertionPosition,
      },
    ],
    transaction: compiled.transaction,
    sourceMutation: sourceStep.forward,
    sourceOperationId,
  };
}

function compileMixedTextAndMathProposal(
  state: EditorState,
  proposal: AiEditProposal,
  sourceOperationId: string
): CompileAiEditProposalResult {
  const sourceState = getLunarSourceState(state)!;
  const edits: Array<ResolvedTextEdit | ResolvedMathEdit> = [];

  for (const operation of proposal.operations) {
    if (operation.type === 'replace_text') {
      const node = sourceState.document.nodes.get(operation.target.sourceKey);
      if (!node) {
        return reject(
          'target-not-found',
          `Source node ${operation.target.sourceKey} was not found.`,
          {
            proposalId: proposal.proposalId,
            operationId: operation.operationId,
          }
        );
      }
      if (node.kind !== 'text') {
        return reject(
          'target-not-text',
          `Source node ${operation.target.sourceKey} is not text.`,
          {
            proposalId: proposal.proposalId,
            operationId: operation.operationId,
          }
        );
      }
      if (
        operation.target.from > operation.target.to ||
        operation.target.to > node.value.length
      ) {
        return reject(
          'invalid-target-range',
          `Source range ${operation.target.from}:${operation.target.to} is invalid for text node ${node.key}.`,
          {
            proposalId: proposal.proposalId,
            operationId: operation.operationId,
          }
        );
      }
      const currentText = node.value.slice(
        operation.target.from,
        operation.target.to
      );
      if (currentText !== operation.target.expectedText) {
        return reject(
          'expected-text-mismatch',
          `Source text ${node.key} no longer matches the AI proposal.`,
          {
            proposalId: proposal.proposalId,
            operationId: operation.operationId,
          }
        );
      }
      const pmFrom = findLunarPmTextPosition(
        sourceState.sourceMap,
        node.key,
        operation.target.from,
        1
      );
      const pmTo = findLunarPmTextPosition(
        sourceState.sourceMap,
        node.key,
        operation.target.to,
        operation.target.from === operation.target.to ? 1 : -1
      );
      if (pmFrom === undefined || pmTo === undefined || pmFrom > pmTo) {
        return reject(
          'target-unmapped',
          `Source range ${node.key}:${operation.target.from}-${operation.target.to} has no exact ProseMirror mapping.`,
          {
            proposalId: proposal.proposalId,
            operationId: operation.operationId,
          }
        );
      }
      if (
        state.doc.textBetween(pmFrom, pmTo, '', '') !==
        operation.target.expectedText
      ) {
        return reject(
          'target-unmapped',
          `Mapped ProseMirror text does not match source range ${node.key}.`,
          {
            proposalId: proposal.proposalId,
            operationId: operation.operationId,
          }
        );
      }
      edits.push({
        operation,
        mutation: createReplaceTextMutation(
          sourceState.document,
          node.key,
          operation.target.from,
          operation.target.to,
          operation.value
        ),
        change: {
          operationId: operation.operationId,
          sourceKey: node.key,
          sourceFrom: operation.target.from,
          sourceTo: operation.target.to,
          before: operation.target.expectedText,
          after: operation.value,
          contextBefore: takeCodePointsBefore(
            node.value,
            operation.target.from
          ),
          contextAfter: takeCodePointsAfter(node.value, operation.target.to),
          pmFrom,
          pmTo,
        },
        pmFrom,
        pmTo,
      });
      continue;
    }

    if (operation.type !== 'set_math_latex') {
      return reject(
        'unsupported-operation',
        `AI operation ${operation.type} cannot be combined in one proposal.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    const target = operation.target;
    const sourceNode = sourceState.document.nodes.get(target.sourceKey);
    if (!sourceNode) {
      return reject(
        'target-not-found',
        `Math source node ${target.sourceKey} was not found.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    if (sourceNode.kind !== 'element') {
      return reject(
        'invalid-target-range',
        `Math source node ${target.sourceKey} is not an element.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    const attributes = new Map(
      sourceNode.attributes.map((attribute) => [
        attribute.name,
        attribute.value,
      ])
    );
    if (
      sourceNode.tagName !== target.expectedTagName ||
      attributes.get('data-type') !== 'math' ||
      attributes.get('data-display') !== target.expectedDisplay ||
      (attributes.get('data-latex') || '') !== target.expectedLatex
    ) {
      return reject(
        'expected-text-mismatch',
        `Math source node ${target.sourceKey} no longer matches the AI proposal.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    const elementRange = findLunarSourceElementRange(
      sourceState.sourceMap,
      target.sourceKey
    );
    const pmNode = elementRange
      ? state.doc.nodeAt(elementRange.pmFrom)
      : undefined;
    const expectedNodeType =
      target.expectedDisplay === 'inline' ? 'math_inline' : 'math_block';
    if (
      !elementRange ||
      !pmNode ||
      elementRange.nodeType !== expectedNodeType ||
      pmNode.type.name !== expectedNodeType ||
      pmNode.attrs.sourceKey !== target.sourceKey ||
      pmNode.attrs.latex !== target.expectedLatex
    ) {
      return reject(
        'target-unmapped',
        `Math source node ${target.sourceKey} has no matching ProseMirror node.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    edits.push({
      operation,
      node: pmNode,
      change: {
        operationId: operation.operationId,
        sourceKey: target.sourceKey,
        sourceFrom: 0,
        sourceTo: target.expectedLatex.length,
        before: target.expectedLatex,
        after: operation.value,
        contextBefore: state.doc.textBetween(
          Math.max(0, elementRange.pmFrom - previewContextCharacters),
          elementRange.pmFrom,
          '',
          ''
        ),
        contextAfter: state.doc.textBetween(
          elementRange.pmTo,
          Math.min(
            state.doc.content.size,
            elementRange.pmTo + previewContextCharacters
          ),
          '',
          ''
        ),
        pmFrom: elementRange.pmFrom,
        pmTo: elementRange.pmTo,
      },
      pmFrom: elementRange.pmFrom,
      pmTo: elementRange.pmTo,
    });
  }

  const pmRangeFailure = validatePmRanges(edits);
  if (pmRangeFailure) {
    return pmRangeFailure;
  }
  const descendingEdits = [...edits].sort(
    (left, right) => right.pmFrom - left.pmFrom || right.pmTo - left.pmTo
  );
  const transaction = closeHistory(state.tr);
  descendingEdits.forEach((edit) => {
    if (!('node' in edit)) {
      transaction.insertText(edit.operation.value, edit.pmFrom, edit.pmTo);
      return;
    }
    transaction.setNodeMarkup(
      edit.pmFrom,
      undefined,
      { ...edit.node.attrs, latex: edit.operation.value },
      edit.node.marks
    );
  });

  const sourceUnitCompiled = compileSourceUnitTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: sourceOperationId }
  );
  const compiled =
    sourceUnitCompiled.kind === 'compiled'
      ? sourceUnitCompiled
      : compileSourceStructuralTransaction(
          transaction,
          sourceState.document,
          sourceState.sourceMap,
          { operationId: sourceOperationId }
        );
  if (compiled.kind !== 'compiled') {
    return reject('source-mutation-failed', compiled.message, {
      requestId: proposal.requestId,
      proposalId: proposal.proposalId,
    });
  }
  const sourceStep = getSourceMutationSteps(compiled.transaction.steps).at(-1);
  if (!sourceStep) {
    return reject(
      'source-mutation-failed',
      'The source compiler did not produce a SourceMutationStep for the mixed edit.',
      { requestId: proposal.requestId, proposalId: proposal.proposalId }
    );
  }
  compiled.transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);

  return {
    kind: 'compiled',
    proposal,
    changes: edits.map((edit) => edit.change),
    transaction: compiled.transaction,
    sourceMutation: sourceStep.forward,
    sourceOperationId,
  };
}

export function compileAiEditProposal(
  state: EditorState,
  value: unknown,
  options: CompileAiEditProposalOptions
): CompileAiEditProposalResult {
  const parsed = parseProposal(value);
  if ('kind' in parsed) {
    return parsed;
  }
  const proposal = parsed;
  if (proposal.requestId !== options.requestId) {
    return reject(
      'request-mismatch',
      `AI proposal belongs to request ${proposal.requestId}, not ${options.requestId}.`,
      { requestId: proposal.requestId, proposalId: proposal.proposalId }
    );
  }

  const sourceState = getLunarSourceState(state);
  if (!sourceState) {
    return reject(
      'source-state-unavailable',
      'Lunar source state is not available.',
      { requestId: proposal.requestId, proposalId: proposal.proposalId }
    );
  }
  if (sourceState.status !== 'synchronized') {
    return reject(
      'source-state-not-synchronized',
      `AI edits cannot be applied while source state is ${sourceState.status}.`,
      { requestId: proposal.requestId, proposalId: proposal.proposalId }
    );
  }
  if (sourceState.sourceMap.sourceRevision !== sourceState.document.revision) {
    return reject(
      'source-map-stale',
      'The SourceMap revision does not match the SourceDocument revision.',
      { requestId: proposal.requestId, proposalId: proposal.proposalId }
    );
  }
  if (proposal.baseVersion.generation !== sourceState.sourceGeneration) {
    return reject(
      'stale-generation',
      `AI proposal generation ${proposal.baseVersion.generation} does not match current generation ${sourceState.sourceGeneration}.`,
      {
        requestId: proposal.requestId,
        proposalId: proposal.proposalId,
        currentVersion: {
          generation: sourceState.sourceGeneration,
          revision: sourceState.document.revision,
        },
      }
    );
  }
  if (proposal.baseVersion.revision !== sourceState.document.revision) {
    return reject(
      'stale-revision',
      `AI proposal revision ${proposal.baseVersion.revision} does not match current revision ${sourceState.document.revision}.`,
      {
        requestId: proposal.requestId,
        proposalId: proposal.proposalId,
        currentVersion: {
          generation: sourceState.sourceGeneration,
          revision: sourceState.document.revision,
        },
      }
    );
  }

  const sourceOperationId =
    options.sourceOperationId || `ai-edit:${proposal.proposalId}`;
  const upsertSummary = proposal.operations.find(
    (operation): operation is AiUpsertSummaryOperation =>
      operation.type === 'upsert_summary'
  );
  if (upsertSummary) {
    return compileUpsertSummaryProposal(
      state,
      proposal,
      upsertSummary,
      sourceOperationId
    );
  }
  const insertMath = proposal.operations.find(
    (operation): operation is AiInsertMathOperation =>
      operation.type === 'insert_math'
  );
  if (insertMath) {
    return compileInsertMathProposal(
      state,
      proposal,
      insertMath,
      sourceOperationId
    );
  }
  const formatSelections = proposal.operations.filter(
    (operation): operation is AiFormatSelectionOperation =>
      operation.type === 'format_selection'
  );
  const legacyWrapSelection = proposal.operations.find(
    (operation): operation is AiWrapSelectionOperation =>
      operation.type === 'wrap_selection'
  );
  if (formatSelections.length || legacyWrapSelection) {
    const normalizedFormatSelections: readonly AiFormatSelectionOperation[] =
      formatSelections.length
        ? formatSelections
        : [
            {
              operationId: legacyWrapSelection!.operationId,
              type: 'format_selection',
              target: legacyWrapSelection!.target,
              addTags: [legacyWrapSelection!.tagName],
              removeTags: [],
            },
          ];
    return compileFormatSelectionProposal(
      state,
      proposal,
      normalizedFormatSelections,
      sourceOperationId
    );
  }
  if (
    proposal.operations.length > 1 &&
    proposal.operations.some((operation) => operation.type === 'set_math_latex')
  ) {
    return compileMixedTextAndMathProposal(state, proposal, sourceOperationId);
  }
  const setMathLatex = proposal.operations.find(
    (operation): operation is AiSetMathLatexOperation =>
      operation.type === 'set_math_latex'
  );
  if (setMathLatex) {
    return compileSetMathLatexProposal(
      state,
      proposal,
      setMathLatex,
      sourceOperationId
    );
  }
  const replaceBlockRange = proposal.operations.find(
    (operation): operation is AiReplaceBlockRangeOperation =>
      operation.type === 'replace_block_range'
  );
  if (replaceBlockRange) {
    return compileReplaceBlockRangeProposal(
      state,
      proposal,
      replaceBlockRange,
      sourceOperationId
    );
  }
  const replaceSelection = proposal.operations.find(
    (operation): operation is AiReplaceSelectionOperation =>
      operation.type === 'replace_selection'
  );
  if (replaceSelection) {
    return compileReplaceSelectionProposal(
      state,
      proposal,
      replaceSelection,
      sourceOperationId
    );
  }

  const edits: ResolvedTextEdit[] = [];
  for (const operation of proposal.operations) {
    if (operation.type !== 'replace_text') {
      return reject(
        'unsupported-operation',
        `AI operation ${operation.type} is not supported in this proposal shape.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    const node = sourceState.document.nodes.get(operation.target.sourceKey);
    if (!node) {
      return reject(
        'target-not-found',
        `Source node ${operation.target.sourceKey} was not found.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    if (node.kind !== 'text') {
      return reject(
        'target-not-text',
        `Source node ${operation.target.sourceKey} is not text.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    if (
      operation.target.from > operation.target.to ||
      operation.target.to > node.value.length
    ) {
      return reject(
        'invalid-target-range',
        `Source range ${operation.target.from}:${operation.target.to} is invalid for text node ${node.key}.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    const currentText = node.value.slice(
      operation.target.from,
      operation.target.to
    );
    if (currentText !== operation.target.expectedText) {
      return reject(
        'expected-text-mismatch',
        `Source text ${node.key} no longer matches the AI proposal.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    const pmFrom = findLunarPmTextPosition(
      sourceState.sourceMap,
      node.key,
      operation.target.from,
      1
    );
    const pmTo = findLunarPmTextPosition(
      sourceState.sourceMap,
      node.key,
      operation.target.to,
      operation.target.from === operation.target.to ? 1 : -1
    );
    if (pmFrom === undefined || pmTo === undefined || pmFrom > pmTo) {
      return reject(
        'target-unmapped',
        `Source range ${node.key}:${operation.target.from}-${operation.target.to} has no exact ProseMirror mapping.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    if (
      state.doc.textBetween(pmFrom, pmTo, '', '') !==
      operation.target.expectedText
    ) {
      return reject(
        'target-unmapped',
        `Mapped ProseMirror text does not match source range ${node.key}.`,
        { proposalId: proposal.proposalId, operationId: operation.operationId }
      );
    }
    edits.push({
      operation,
      mutation: createReplaceTextMutation(
        sourceState.document,
        node.key,
        operation.target.from,
        operation.target.to,
        operation.value
      ),
      change: {
        operationId: operation.operationId,
        sourceKey: node.key,
        sourceFrom: operation.target.from,
        sourceTo: operation.target.to,
        before: operation.target.expectedText,
        after: operation.value,
        contextBefore: takeCodePointsBefore(node.value, operation.target.from),
        contextAfter: takeCodePointsAfter(node.value, operation.target.to),
        pmFrom,
        pmTo,
      },
      pmFrom,
      pmTo,
    });
  }

  const pmRangeFailure = validatePmRanges(edits);
  if (pmRangeFailure) {
    return pmRangeFailure;
  }
  const descendingEdits = [...edits].sort(
    (left, right) => right.pmFrom - left.pmFrom || right.pmTo - left.pmTo
  );
  const forward = createSourceMutationBatch(
    descendingEdits.map((edit) => edit.mutation),
    sourceOperationId
  );

  let applied;
  try {
    applied = applySourceMutationBatch(sourceState.document, forward);
  } catch (error) {
    const message =
      error instanceof SourceMutationError || error instanceof Error
        ? error.message
        : 'AI source mutation failed.';
    return reject('source-mutation-failed', message, {
      requestId: proposal.requestId,
      proposalId: proposal.proposalId,
    });
  }

  const transaction = closeHistory(state.tr);
  let projection;
  try {
    descendingEdits.forEach((edit) => {
      transaction.insertText(edit.operation.value, edit.pmFrom, edit.pmTo);
    });
    projection = projectLunarSourceDocument(applied.document);
  } catch (error) {
    return reject(
      'source-projection-mismatch',
      error instanceof Error ? error.message : 'AI source projection failed.',
      { requestId: proposal.requestId, proposalId: proposal.proposalId }
    );
  }
  if (!projection.doc.eq(transaction.doc)) {
    return reject(
      'source-projection-mismatch',
      'AI source mutations do not reproduce the resulting ProseMirror document.',
      { requestId: proposal.requestId, proposalId: proposal.proposalId }
    );
  }

  transaction.step(
    new SourceMutationStep(
      forward,
      applied.inverse,
      projection.sourceMap,
      sourceState.sourceMap
    )
  );
  transaction.setMeta(AI_EDIT_TRANSACTION_META, {
    requestId: proposal.requestId,
    proposalId: proposal.proposalId,
    sourceOperationId,
  } satisfies AiEditTransactionMeta);

  return {
    kind: 'compiled',
    proposal,
    changes: edits.map((edit) => edit.change),
    transaction,
    sourceMutation: forward,
    sourceOperationId,
  };
}

export function applyAiEditProposal(
  view: EditorView,
  value: unknown,
  options: CompileAiEditProposalOptions
) {
  const result = compileAiEditProposal(view.state, value, options);
  if (result.kind === 'compiled') {
    view.dispatch(result.transaction);
  }
  return result;
}
