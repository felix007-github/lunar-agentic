import { closeHistory } from 'prosemirror-history';
import type { Node as ProseMirrorNode } from 'prosemirror-model';
import {
  TextSelection,
  type EditorState,
  type Transaction,
} from 'prosemirror-state';
import type { EditorView } from 'prosemirror-view';
import { createAiEditorContext } from '../ai/context-builder';
import type {
  AiMultiBlockTextRangeAnchor,
  AiTextRangeAnchor,
} from '../ai/protocol';
import {
  applyLunarInlineFormattingEdit,
  getLunarInlineFormattingTagsAt,
  isLunarInlineFormattingRangeSupported,
  type LunarInlineFormattingTagName,
} from '../formatting';
import { findLunarPmTextPosition } from '../source/source-map';
import {
  isSourceParentNode,
  type SourceDocument,
  type SourceNode,
} from '../source/model';
import {
  getLunarSourceState,
  type LunarSourceState,
} from '../source/source-map-plugin';
import { getSourceMutationSteps } from '../source/source-mutation-step';
import { compileSourceStructuralTransaction } from '../source/structural-compiler';
import { compileSourceUnitTransaction } from '../source/source-unit-compiler';

export const LUNAR_SELECTION_FORMATTING_TAG_NAMES = [
  'b',
  'i',
  'u',
  's',
  'sup',
  'sub',
] as const satisfies readonly LunarInlineFormattingTagName[];

export type LunarSelectionFormattingTagName =
  (typeof LUNAR_SELECTION_FORMATTING_TAG_NAMES)[number];
export type LunarSelectionFormattingValue = 'active' | 'inactive' | 'mixed';

export type LunarSelectionFormattingState = {
  available: boolean;
  tags: Record<
    LunarSelectionFormattingTagName,
    LunarSelectionFormattingValue
  >;
};

export const EMPTY_LUNAR_SELECTION_FORMATTING_STATE:
LunarSelectionFormattingState = {
  available: false,
  tags: {
    b: 'inactive',
    i: 'inactive',
    u: 'inactive',
    s: 'inactive',
    sup: 'inactive',
    sub: 'inactive',
  },
};

export const LUNAR_INLINE_FORMATTING_TRANSACTION_META =
  'lunar-inline-formatting';

export type LunarInlineFormattingTransactionMeta = {
  tagName: LunarInlineFormattingTagName;
  action: 'add' | 'remove';
  sourceOperationId: string;
};

export type ToggleLunarInlineFormattingResult =
  | {
      kind: 'applied';
      transaction: Transaction;
      action: 'add' | 'remove';
    }
  | {
      kind: 'rejected';
      message: string;
    };

type ResolvedSelectionRange = {
  target: AiTextRangeAnchor;
  pmFrom: number;
  pmTo: number;
  activeTags: ReadonlySet<LunarInlineFormattingTagName>;
};

type SelectionTargetResult =
  | { ok: true; targets: readonly AiTextRangeAnchor[] }
  | { ok: false; message: string };

type ResolvedSelectionRangesResult =
  | {
      ok: true;
      sourceState: LunarSourceState;
      ranges: readonly ResolvedSelectionRange[];
    }
  | { ok: false; message: string };

function reject(message: string): ToggleLunarInlineFormattingResult {
  return { kind: 'rejected', message };
}

function findPmPositionAtTextOffset(
  doc: ProseMirrorNode,
  textOffset: number,
  association: -1 | 1,
) {
  let consumed = 0;
  let position: number | undefined;
  doc.descendants((node, nodePosition) => {
    if (position !== undefined || !node.isText) {
      return position === undefined;
    }
    const length = node.text?.length || 0;
    const end = consumed + length;
    const ownsBoundary = textOffset === consumed
      ? association > 0
      : textOffset === end
        ? association < 0
        : textOffset > consumed && textOffset < end;
    if (ownsBoundary) {
      position = nodePosition + textOffset - consumed;
      return false;
    }
    consumed = end;
    return true;
  });
  return position;
}

function collectSourceTextNodesInOrder(
  document: SourceDocument,
  rootKey: string,
) {
  const nodes: Array<Extract<SourceNode, { kind: 'text' }>> = [];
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
      nodes.push(node);
      return;
    }
    if (isSourceParentNode(node)) {
      node.childKeys.forEach(visit);
    }
  };
  visit(rootKey);
  return nodes;
}

function collectMultiBlockSelectionTargets(
  document: SourceDocument,
  target: AiMultiBlockTextRangeAnchor,
): SelectionTargetResult {
  const textNodes = target.sourceUnitKeys.flatMap((sourceUnitKey) =>
    collectSourceTextNodesInOrder(document, sourceUnitKey),
  );
  const startIndex = textNodes.findIndex(
    (node) => node.key === target.start.sourceKey,
  );
  const endIndex = textNodes.findIndex(
    (node) => node.key === target.end.sourceKey,
  );
  if (startIndex < 0 || endIndex < startIndex) {
    return {
      ok: false,
      message: 'The cross-block formatting selection is no longer ordered.',
    };
  }
  const targets = textNodes
    .slice(startIndex, endIndex + 1)
    .map((node, index, selectedNodes) => {
      const from = index === 0 ? target.start.from : 0;
      const to = index === selectedNodes.length - 1
        ? target.end.to
        : node.value.length;
      return {
        sourceKey: node.key,
        from,
        to,
        expectedText: node.value.slice(from, to),
      } satisfies AiTextRangeAnchor;
    });
  if (
    targets[0]?.expectedText !== target.start.expectedText ||
    targets.at(-1)?.expectedText !== target.end.expectedText
  ) {
    return {
      ok: false,
      message: 'The cross-block formatting boundaries are no longer exact.',
    };
  }
  return { ok: true, targets };
}

function collectSelectionTargets(state: EditorState): SelectionTargetResult {
  const context = createAiEditorContext(state, {
    nearbySiblingCount: 0,
    includeOutline: false,
    includeDocumentEditCandidates: false,
    includeDocumentMathCandidates: false,
    maxContentCharacters: 1,
  });
  if (context.ok === false) {
    return { ok: false as const, message: context.message };
  }
  const selection = context.value.context.selection;
  let targets: readonly AiTextRangeAnchor[] = [];
  if (selection.kind === 'text') {
    targets = [selection.range];
  } else if (selection.kind === 'multi_text') {
    targets = selection.target.ranges;
  } else if (selection.kind === 'multi_block_text') {
    const sourceState = getLunarSourceState(state);
    if (!sourceState) {
      return {
        ok: false,
        message: 'The cross-block formatting source is unavailable.',
      };
    }
    const collected = collectMultiBlockSelectionTargets(
      sourceState.document,
      selection.target,
    );
    if (!collected.ok) {
      return collected;
    }
    targets = collected.targets;
  }
  const nonEmptyTargets = targets.flatMap((target) => {
    const leadingSpaces = target.expectedText.match(/^ +/)?.[0].length || 0;
    const trailingSpaces = target.expectedText.match(/ +$/)?.[0].length || 0;
    const from = target.from + leadingSpaces;
    const to = target.to - trailingSpaces;
    return from < to
      ? [{
          ...target,
          from,
          to,
          expectedText: target.expectedText.slice(
            leadingSpaces,
            target.expectedText.length - trailingSpaces,
          ),
        }]
      : [];
  });
  if (!nonEmptyTargets.length) {
    return {
      ok: false as const,
      message: 'Select text inside one paragraph-like block before formatting.',
    };
  }
  return { ok: true as const, targets: nonEmptyTargets };
}

function resolveSelectionRanges(
  state: EditorState,
): ResolvedSelectionRangesResult {
  const sourceState = getLunarSourceState(state);
  if (
    !sourceState ||
    sourceState.status !== 'synchronized' ||
    sourceState.sourceMap.sourceRevision !== sourceState.document.revision
  ) {
    return {
      ok: false as const,
      message: 'Inline formatting requires synchronized editor source.',
    };
  }
  const collected = collectSelectionTargets(state);
  if (collected.ok === false) {
    return { ok: false, message: collected.message };
  }

  const ranges: ResolvedSelectionRange[] = [];
  for (const target of collected.targets) {
    const sourceNode = sourceState.document.nodes.get(target.sourceKey);
    if (
      !sourceNode ||
      sourceNode.kind !== 'text' ||
      target.from >= target.to ||
      target.to > sourceNode.value.length ||
      sourceNode.value.slice(target.from, target.to) !== target.expectedText
    ) {
      return {
        ok: false as const,
        message: 'The selected source text is no longer an exact formatting target.',
      };
    }
    const pmFrom = findLunarPmTextPosition(
      sourceState.sourceMap,
      target.sourceKey,
      target.from,
      1,
    );
    const pmTo = findLunarPmTextPosition(
      sourceState.sourceMap,
      target.sourceKey,
      target.to,
      -1,
    );
    if (
      pmFrom === undefined ||
      pmTo === undefined ||
      pmFrom >= pmTo ||
      state.doc.textBetween(pmFrom, pmTo, '', '') !== target.expectedText
    ) {
      return {
        ok: false as const,
        message: 'The selected text does not have an exact editor mapping.',
      };
    }
    if (!isLunarInlineFormattingRangeSupported(state, pmFrom, pmTo)) {
      return {
        ok: false as const,
        message: 'Inline formatting is unavailable for this selection.',
      };
    }
    ranges.push({
      target,
      pmFrom,
      pmTo,
      activeTags: getLunarInlineFormattingTagsAt(state, pmFrom),
    });
  }
  return { ok: true as const, sourceState, ranges };
}

export function getLunarSelectionFormattingState(
  state: EditorState | undefined,
): LunarSelectionFormattingState {
  if (!state || state.selection.empty) {
    return EMPTY_LUNAR_SELECTION_FORMATTING_STATE;
  }
  const resolved = resolveSelectionRanges(state);
  if (!resolved.ok) {
    return EMPTY_LUNAR_SELECTION_FORMATTING_STATE;
  }

  const tags = Object.fromEntries(
    LUNAR_SELECTION_FORMATTING_TAG_NAMES.map((tagName) => {
      const activeCount = resolved.ranges.filter(
        (range) => range.activeTags.has(tagName),
      ).length;
      const value: LunarSelectionFormattingValue = activeCount === 0
        ? 'inactive'
        : activeCount === resolved.ranges.length
          ? 'active'
          : 'mixed';
      return [tagName, value];
    }),
  ) as LunarSelectionFormattingState['tags'];
  return { available: true, tags };
}

export function createToggleLunarInlineFormattingTransaction(
  state: EditorState,
  tagName: LunarInlineFormattingTagName,
): ToggleLunarInlineFormattingResult {
  const resolved = resolveSelectionRanges(state);
  if (resolved.ok === false) {
    return reject(resolved.message);
  }

  const action = resolved.ranges.every(
    (range) => range.activeTags.has(tagName),
  ) ? 'remove' : 'add';
  const oppositeTag: LunarInlineFormattingTagName | undefined = tagName === 'sup'
    ? 'sub'
    : tagName === 'sub'
      ? 'sup'
      : undefined;
  const edits = resolved.ranges.flatMap((range) => {
    const active = range.activeTags.has(tagName);
    if (action === 'add' && active) {
      return [];
    }
    const addTags: LunarInlineFormattingTagName[] = action === 'add'
      ? [tagName]
      : [];
    const removeTags: LunarInlineFormattingTagName[] = action === 'remove'
      ? [tagName]
      : oppositeTag && range.activeTags.has(oppositeTag)
        ? [oppositeTag]
        : [];
    return [{
      range,
      addTags,
      removeTags,
    }];
  });
  if (!edits.length) {
    return reject('The selected text already has the requested formatting state.');
  }

  const selectedTextBefore = state.doc.textBetween(
    0,
    state.selection.from,
    '',
    '',
  ).length;
  const selectedTextLength = state.doc.textBetween(
    state.selection.from,
    state.selection.to,
    '',
    '',
  ).length;
  const transaction = closeHistory(state.tr);
  for (const edit of [...edits].sort((left, right) => (
    right.range.pmFrom - left.range.pmFrom ||
    right.range.pmTo - left.range.pmTo
  ))) {
    const applied = applyLunarInlineFormattingEdit(state, transaction, {
      from: edit.range.pmFrom,
      to: edit.range.pmTo,
      expectedText: edit.range.target.expectedText,
      addTags: edit.addTags,
      removeTags: edit.removeTags,
    });
    if (applied.kind !== 'applied') {
      return reject(applied.message);
    }
  }
  const selectionFrom = findPmPositionAtTextOffset(
    transaction.doc,
    selectedTextBefore,
    1,
  );
  const selectionTo = findPmPositionAtTextOffset(
    transaction.doc,
    selectedTextBefore + selectedTextLength,
    -1,
  );
  if (
    selectionFrom !== undefined &&
    selectionTo !== undefined &&
    selectionFrom < selectionTo
  ) {
    transaction.setSelection(TextSelection.create(
      transaction.doc,
      selectionFrom,
      selectionTo,
    ));
  }

  const sourceOperationId = [
    'inline-format',
    tagName,
    Date.now(),
  ].join(':');
  const sourceUnitCompiled = compileSourceUnitTransaction(
    transaction,
    resolved.sourceState.document,
    resolved.sourceState.sourceMap,
    { operationId: sourceOperationId },
  );
  const compiled = sourceUnitCompiled.kind === 'compiled'
    ? sourceUnitCompiled
    : compileSourceStructuralTransaction(
        transaction,
        resolved.sourceState.document,
        resolved.sourceState.sourceMap,
        { operationId: sourceOperationId },
      );
  if (compiled.kind !== 'compiled') {
    return reject(compiled.message);
  }
  if (!getSourceMutationSteps(compiled.transaction.steps).length) {
    return reject('The source compiler did not record the formatting change.');
  }
  compiled.transaction.setMeta(LUNAR_INLINE_FORMATTING_TRANSACTION_META, {
    tagName,
    action,
    sourceOperationId,
  } satisfies LunarInlineFormattingTransactionMeta);

  return { kind: 'applied', transaction: compiled.transaction, action };
}

export function toggleLunarInlineFormatting(
  view: EditorView,
  tagName: LunarInlineFormattingTagName,
) {
  const result = createToggleLunarInlineFormattingTransaction(
    view.state,
    tagName,
  );
  if (result.kind === 'applied') {
    view.dispatch(result.transaction);
  }
  return result;
}

export function toggleLunarInlineFormattingCommand(
  tagName: LunarInlineFormattingTagName,
) {
  return (
    state: EditorState,
    dispatch?: (transaction: Transaction) => void,
  ) => {
    const result = createToggleLunarInlineFormattingTransaction(state, tagName);
    if (result.kind !== 'applied') {
      return false;
    }
    dispatch?.(result.transaction);
    return true;
  };
}
