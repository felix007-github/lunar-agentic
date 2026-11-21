import { createNodeCatalog } from './node-operations';
import {
  NodeSelection,
  TextSelection,
  type EditorState,
  type Node as ProseMirrorNode,
} from '@mache-hangar/lunar-editor-core/pm';
import { getLunarActiveDataTypeTagPosition } from '../decorations/index';
import {
  isSourceParentNode,
  type SourceDocument,
  type SourceNode,
} from '@mache-hangar/lunar-editor-core/source/model';
import {
  findLunarSourceElementRange,
  findSourceTextLocation,
  getLunarSourceElementRanges,
  getLunarSourceTextSpans,
  type LunarSourceElementRange,
  type LunarSourceTextSpan,
} from '@mache-hangar/lunar-editor-core/source/source-map';
import { getLunarSourceState } from '@mache-hangar/lunar-editor-core/source/source-map-plugin';
import { serializeSourceNode } from '@mache-hangar/lunar-editor-core/source/serializer';
import {
  AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS,
  AI_DOCUMENT_STRUCTURE_VERSION,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
  AI_MAX_EDIT_OPERATIONS,
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_TRUNCATED_SOURCE_KEYS,
  type AiDocumentOutlineItem,
  type AiDocumentEditCandidate,
  type AiDocumentStructure,
  type AiDocumentStructureBlock,
  type AiDocumentStructureBlockKind,
  type AiDocumentVersion,
  type AiEditorContext,
  type AiEditorContextBudget,
  type AiInlineFormattingTagName,
  type AiLiteralFormattingTargetScope,
  type AiMathEditCandidate,
  type AiMathNodeAnchor,
  type AiRetrievalCatalog,
  type AiRetrievalChunk,
  type AiSelectionContext,
  type AiSourceNodeContext,
  type AiTextRangeAnchor,
} from './protocol';
import { collectAiSiblingBlockRangeUnitKeys } from './block-range';
/*
 * Keep the exact selected text outside this budget. It is a validated source
 * anchor and truncating it would make a later proposal impossible to verify.
 */
type MutableContextBudget = {
  maxContentCharacters: number;
  usedContentCharacters: number;
  truncated: boolean;
  omittedNearbyNodeCount: number;
  truncatedSourceKeys: Set<string>;
};

export type AiEditorContextUnavailableCode =
  | 'source-state-unavailable'
  | 'source-not-synchronized'
  | 'source-map-stale'
  | 'editor-state-unavailable'
  | 'selection-not-supported'
  | 'selection-unmapped'
  | 'selection-mapping-inexact'
  | 'selection-spans-multiple-source-nodes'
  | 'selection-spans-multiple-source-units'
  | 'selection-source-mismatch'
  | 'retrieval-version-stale'
  | 'retrieval-chunk-not-found';

export type AiEditorContextSnapshot = {
  baseVersion: AiDocumentVersion;
  context: AiEditorContext;
};

export type AiEditorContextUnavailable = {
  ok: false;
  code: AiEditorContextUnavailableCode;
  message: string;
};

export type AiEditorContextResult =
  | { ok: true; value: AiEditorContextSnapshot }
  | AiEditorContextUnavailable;

export type CreateAiEditorContextOptions = {
  includeNodeCandidates?: boolean;
  /** Read the live selection, or deliberately build a document-scope context. */
  selectionScope?: 'current' | 'document';
  nearbySiblingCount?: number;
  includeOutline?: boolean;
  maxOutlineItems?: number;
  maxContentCharacters?: number;
  includeDocumentEditCandidates?: boolean;
  maxDocumentEditCandidates?: number;
  /** Include an ordered, read-only semantic document view for comprehension. */
  includeDocumentStructure?: boolean;
  maxDocumentStructureBlocks?: number;
  /** Include ordered, trusted math targets when there is no selection. */
  includeDocumentMathCandidates?: boolean;
  /** Restrict no-selection candidates to chunks returned by hybrid retrieval. */
  retrievedChunkIds?: readonly string[];
  /** Exhaustively keep candidates for this exact literal replacement intent. */
  literalReplacement?: {
    matchText: string;
    replacementText: string;
  };
  /** Exhaustively keep candidates for this exact literal formatting intent. */
  literalFormatting?: {
    matchText: string;
    targetScope: AiLiteralFormattingTargetScope;
    addTags: readonly AiInlineFormattingTagName[];
    removeTags: readonly AiInlineFormattingTagName[];
  };
  /** Reject retrieved chunks if the source changed after the catalog was built. */
  retrievalBaseVersion?: AiDocumentVersion;
};

export type AiRetrievalCatalogResult =
  | { ok: true; value: AiRetrievalCatalog }
  | AiEditorContextUnavailable;

type ParentIndex = ReadonlyMap<string, string>;

function unavailable(
  code: AiEditorContextUnavailableCode,
  message: string
): AiEditorContextUnavailable {
  return { ok: false, code, message };
}

function normalizeLimit(value: number | undefined, fallback: number) {
  return Number.isInteger(value) && value! >= 0 ? value! : fallback;
}

function normalizeContentLimit(value: number | undefined) {
  if (!Number.isInteger(value) || value! < 0) {
    return AI_DEFAULT_CONTEXT_CONTENT_CHARACTERS;
  }
  return Math.min(value!, AI_MAX_CONTEXT_CONTENT_CHARACTERS);
}

function takeBudgetedContent(
  budget: MutableContextBudget,
  sourceKey: string,
  value: string
) {
  if (!value) {
    return value;
  }
  const remaining = budget.maxContentCharacters - budget.usedContentCharacters;
  if (remaining <= 0) {
    budget.truncated = true;
    budget.truncatedSourceKeys.add(sourceKey);
    return undefined;
  }
  if (value.length <= remaining) {
    budget.usedContentCharacters += value.length;
    return value;
  }
  budget.usedContentCharacters = budget.maxContentCharacters;
  budget.truncated = true;
  budget.truncatedSourceKeys.add(sourceKey);
  return value.slice(0, remaining);
}

function freezeContextBudget(
  budget: MutableContextBudget
): AiEditorContextBudget {
  return {
    maxContentCharacters: budget.maxContentCharacters,
    usedContentCharacters: budget.usedContentCharacters,
    truncated: budget.truncated,
    omittedNearbyNodeCount: budget.omittedNearbyNodeCount,
    truncatedSourceKeys: [...budget.truncatedSourceKeys].slice(
      0,
      AI_MAX_TRUNCATED_SOURCE_KEYS
    ),
  };
}

function createParentIndex(document: SourceDocument) {
  const parents = new Map<string, string>();
  const visited = new Set<string>();
  const pending = [document.rootKey];
  while (pending.length) {
    const key = pending.pop()!;
    if (visited.has(key)) {
      continue;
    }
    visited.add(key);
    const node = document.nodes.get(key);
    if (!node || !isSourceParentNode(node)) {
      continue;
    }
    node.childKeys.forEach((childKey) => {
      if (!parents.has(childKey)) {
        parents.set(childKey, key);
      }
      pending.push(childKey);
    });
  }
  return parents;
}

function collectNodeText(
  document: SourceDocument,
  key: string,
  visited = new Set<string>()
): string {
  if (visited.has(key)) {
    return '';
  }
  visited.add(key);
  const node = document.nodes.get(key);
  if (!node) {
    return '';
  }
  if (node.kind === 'text') {
    return node.value;
  }
  if (!isSourceParentNode(node)) {
    return '';
  }
  return node.childKeys
    .map((childKey) => collectNodeText(document, childKey, visited))
    .join('');
}

function collectSourceTextNodesInOrder(
  document: SourceDocument,
  rootKey: string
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

function createNodeContext(
  document: SourceDocument,
  parents: ParentIndex,
  key: string,
  includeContent: boolean,
  budget?: MutableContextBudget
): AiSourceNodeContext | undefined {
  const node = document.nodes.get(key);
  if (!node) {
    return undefined;
  }
  const context: AiSourceNodeContext = {
    sourceKey: node.key,
    kind: node.kind,
  };
  const parentSourceKey = parents.get(key);
  if (parentSourceKey) {
    context.parentSourceKey = parentSourceKey;
  }
  if (node.kind === 'element') {
    context.tagName = node.tagName;
    context.attributes = node.attributes.map((attribute) => ({
      name: attribute.name,
      value: attribute.value,
      ...(attribute.namespace ? { namespace: attribute.namespace } : {}),
      ...(attribute.prefix ? { prefix: attribute.prefix } : {}),
    }));
  }
  if (includeContent) {
    const text =
      node.kind === 'text' || node.kind === 'comment'
        ? node.value
        : node.kind === 'element' || node.kind === 'root'
        ? collectNodeText(document, key)
        : undefined;
    const html = serializeSourceNode(document, key);
    const budgetedText =
      text === undefined
        ? undefined
        : budget
        ? takeBudgetedContent(budget, key, text)
        : text;
    const budgetedHtml = budget ? takeBudgetedContent(budget, key, html) : html;
    if (budgetedText !== undefined) {
      context.text = budgetedText;
    }
    if (budgetedHtml !== undefined) {
      context.html = budgetedHtml;
    }
  }
  return context;
}

function isUsefulNearbyNode(node: SourceNode | undefined) {
  return (
    node?.kind === 'element' ||
    (node?.kind === 'text' && Boolean(node.value.trim()))
  );
}

function findNearestMappedBlockKey(
  state: EditorState,
  document: SourceDocument,
  parents: ParentIndex,
  sourceKey: string,
  elementRanges?: ReadonlyMap<string, LunarSourceElementRange>
) {
  let key: string | undefined = sourceKey;
  let firstElementKey: string | undefined;
  while (key) {
    const node = document.nodes.get(key);
    if (node?.kind === 'element') {
      firstElementKey ||= key;
      const range =
        elementRanges?.get(key) ||
        findLunarSourceElementRange(getLunarSourceState(state)!.sourceMap, key);
      if (range && state.schema.nodes[range.nodeType]?.isBlock) {
        return key;
      }
    }
    key = parents.get(key);
  }
  return firstElementKey;
}

function collectExactTextRuns(spans: readonly LunarSourceTextSpan[]) {
  const runs: LunarSourceTextSpan[] = [];
  [...spans]
    .filter((span) => span.exact && span.sourceTo > span.sourceFrom)
    .sort(
      (left, right) =>
        left.sourceFrom - right.sourceFrom || left.pmFrom - right.pmFrom
    )
    .forEach((span) => {
      const previous = runs.at(-1);
      if (
        previous &&
        previous.sourceTo === span.sourceFrom &&
        previous.pmTo === span.pmFrom
      ) {
        runs[runs.length - 1] = {
          ...previous,
          sourceTo: span.sourceTo,
          pmTo: span.pmTo,
        };
        return;
      }
      runs.push({ ...span });
    });
  return runs;
}

function isDescendantOf(
  parents: ParentIndex,
  sourceKey: string,
  ancestorKey: string
) {
  let key: string | undefined = sourceKey;
  while (key) {
    if (key === ancestorKey) {
      return true;
    }
    key = parents.get(key);
  }
  return false;
}

function findPmAncestorSourceKey(state: EditorState, position: number) {
  const resolved = state.doc.resolve(position);
  for (let depth = resolved.depth; depth >= 0; depth -= 1) {
    const sourceKey = resolved.node(depth).attrs?.sourceKey;
    if (typeof sourceKey === 'string' && sourceKey) {
      return sourceKey;
    }
  }
  return undefined;
}

function createTextSelectionContext(
  state: EditorState,
  document: SourceDocument,
  parents: ParentIndex
):
  | { selection: AiSelectionContext; sourceKey?: string }
  | AiEditorContextUnavailable {
  const sourceState = getLunarSourceState(state)!;
  const selection = state.selection as TextSelection;
  const start = findSourceTextLocation(
    sourceState.sourceMap,
    selection.from,
    1
  );

  if (selection.empty) {
    const sourceKey =
      start?.sourceKey || findPmAncestorSourceKey(state, selection.from);
    if (!sourceKey || !document.nodes.has(sourceKey)) {
      return unavailable(
        'selection-unmapped',
        'The ProseMirror caret could not be mapped to a source node.'
      );
    }
    return {
      sourceKey,
      selection: { kind: 'none' },
    };
  }

  const end = findSourceTextLocation(sourceState.sourceMap, selection.to, -1);

  if (!start || !end) {
    return unavailable(
      'selection-unmapped',
      'The ProseMirror selection could not be mapped to source text.'
    );
  }
  if (
    !start.exact ||
    !end.exact ||
    start.sourceOffset === undefined ||
    end.sourceOffset === undefined
  ) {
    return unavailable(
      'selection-mapping-inexact',
      'The ProseMirror selection does not have an exact source text mapping.'
    );
  }
  if (start.sourceKey !== end.sourceKey) {
    const startUnitKey = findNearestMappedBlockKey(
      state,
      document,
      parents,
      start.sourceKey
    );
    const endUnitKey = findNearestMappedBlockKey(
      state,
      document,
      parents,
      end.sourceKey
    );
    if (!startUnitKey || !endUnitKey) {
      return unavailable(
        'selection-spans-multiple-source-units',
        'The text selection does not have paragraph-like SourceUnit boundaries.'
      );
    }

    if (startUnitKey !== endUnitKey) {
      const parentSourceKey = parents.get(startUnitKey);
      if (!parentSourceKey || parents.get(endUnitKey) !== parentSourceKey) {
        return unavailable(
          'selection-spans-multiple-source-units',
          'Cross-paragraph AI selection requires sibling SourceUnits under one direct source parent.'
        );
      }
      const sourceUnitKeys = collectAiSiblingBlockRangeUnitKeys(
        state,
        document,
        sourceState.sourceMap,
        parentSourceKey,
        startUnitKey,
        endUnitKey,
        AI_MAX_EDIT_OPERATIONS
      );
      const startNode = document.nodes.get(start.sourceKey);
      const endNode = document.nodes.get(end.sourceKey);
      if (
        !sourceUnitKeys ||
        !startNode ||
        startNode.kind !== 'text' ||
        !endNode ||
        endNode.kind !== 'text' ||
        !isDescendantOf(parents, startNode.key, startUnitKey) ||
        !isDescendantOf(parents, endNode.key, endUnitKey) ||
        start.sourceOffset > startNode.value.length ||
        end.sourceOffset > endNode.value.length
      ) {
        return unavailable(
          'selection-not-supported',
          'The cross-block selection is not one continuous supported sibling text-block range.'
        );
      }

      return {
        sourceKey: startUnitKey,
        selection: {
          kind: 'multi_block_text',
          target: {
            parentSourceKey,
            sourceUnitKeys,
            start: {
              sourceKey: startNode.key,
              from: start.sourceOffset,
              to: startNode.value.length,
              expectedText: startNode.value.slice(start.sourceOffset),
            },
            end: {
              sourceKey: endNode.key,
              from: 0,
              to: end.sourceOffset,
              expectedText: endNode.value.slice(0, end.sourceOffset),
            },
            expectedText: state.doc.textBetween(
              selection.from,
              selection.to,
              '\n',
              ''
            ),
          },
        },
      };
    }

    const unitTextNodes = collectSourceTextNodesInOrder(document, startUnitKey);
    const startIndex = unitTextNodes.findIndex(
      (node) => node.key === start.sourceKey
    );
    const endIndex = unitTextNodes.findIndex(
      (node) => node.key === end.sourceKey
    );
    if (startIndex < 0 || endIndex <= startIndex) {
      return unavailable(
        'selection-source-mismatch',
        'The selected source text nodes are not ordered inside one SourceUnit.'
      );
    }
    const selectedNodes = unitTextNodes.slice(startIndex, endIndex + 1);
    if (selectedNodes.length > AI_MAX_EDIT_OPERATIONS) {
      return unavailable(
        'selection-not-supported',
        `The selection crosses more than ${AI_MAX_EDIT_OPERATIONS} source text nodes.`
      );
    }
    const selectedRanges: AiTextRangeAnchor[] = selectedNodes.map(
      (node, index) => {
        const from = index === 0 ? start.sourceOffset! : 0;
        const to =
          index === selectedNodes.length - 1
            ? end.sourceOffset!
            : node.value.length;
        return {
          sourceKey: node.key,
          from,
          to,
          expectedText: node.value.slice(from, to),
        };
      }
    );
    const expectedText = state.doc.textBetween(
      selection.from,
      selection.to,
      '',
      ''
    );
    if (
      selectedRanges.length < 2 ||
      selectedRanges.some((range) => range.from > range.to)
    ) {
      return unavailable(
        'selection-mapping-inexact',
        'The selected text cannot be represented as ordered source ranges.'
      );
    }

    return {
      sourceKey: startUnitKey,
      selection: {
        kind: 'multi_text',
        target: {
          sourceUnitKey: startUnitKey,
          ranges: selectedRanges,
          expectedText,
        },
      },
    };
  }
  const node = document.nodes.get(start.sourceKey);
  if (!node || node.kind !== 'text') {
    return unavailable(
      'selection-source-mismatch',
      `Mapped source node ${start.sourceKey} is not a SourceTextNode.`
    );
  }
  const from = start.sourceOffset;
  const to = end.sourceOffset;
  if (from > to || to > node.value.length) {
    return unavailable(
      'selection-source-mismatch',
      `Mapped text range ${from}:${to} is invalid for source node ${node.key}.`
    );
  }
  return {
    sourceKey: node.key,
    selection: {
      kind: 'text',
      range: {
        sourceKey: node.key,
        from,
        to,
        expectedText: node.value.slice(from, to),
      },
    },
  };
}

type DocumentCandidateDraft = AiDocumentEditCandidate & {
  sourceUnitKey: string;
};

function isInsideGeneratedSummary(
  document: SourceDocument,
  parents: ParentIndex,
  sourceKey: string
) {
  let key: string | undefined = sourceKey;
  while (key) {
    const node = document.nodes.get(key);
    if (
      node?.kind === 'element' &&
      node.tagName === 'section' &&
      node.attributes.some(
        (attribute) =>
          attribute.name === 'data-content-type' &&
          attribute.value === 'ai-summary'
      )
    ) {
      return true;
    }
    key = parents.get(key);
  }
  return false;
}

function collectDocumentEditCandidateDrafts(
  state: EditorState,
  document: SourceDocument,
  parents: ParentIndex
) {
  const sourceState = getLunarSourceState(state)!;
  const elementRanges = new Map(
    getLunarSourceElementRanges(sourceState.sourceMap).map(
      (range) => [range.sourceKey, range] as const
    )
  );
  const textSpansBySourceKey = new Map<string, LunarSourceTextSpan[]>();
  getLunarSourceTextSpans(sourceState.sourceMap).forEach((span) => {
    const spans = textSpansBySourceKey.get(span.sourceKey) || [];
    spans.push(span);
    textSpansBySourceKey.set(span.sourceKey, spans);
  });
  const candidateDrafts: DocumentCandidateDraft[] = [];
  const blockContextCache = new Map<
    string,
    {
      tagName: string;
      visibleText: string;
    }
  >();
  for (const sourceText of collectSourceTextNodesInOrder(
    document,
    document.rootKey
  )) {
    if (isInsideGeneratedSummary(document, parents, sourceText.key)) {
      continue;
    }
    const textSpans = textSpansBySourceKey.get(sourceText.key) || [];
    const exactRuns = collectExactTextRuns(textSpans);
    if (!exactRuns.length) {
      continue;
    }

    const sourceUnitKey = findNearestMappedBlockKey(
      state,
      document,
      parents,
      sourceText.key,
      elementRanges
    );
    const sourceUnit = sourceUnitKey
      ? document.nodes.get(sourceUnitKey)
      : undefined;
    if (!sourceUnitKey || sourceUnit?.kind !== 'element') {
      continue;
    }

    let blockContext = blockContextCache.get(sourceUnitKey);
    if (!blockContext) {
      const range = elementRanges.get(sourceUnitKey);
      const visibleText = range
        ? state.doc.textBetween(
            Math.min(range.pmFrom + 1, range.pmTo),
            Math.max(range.pmFrom, range.pmTo - 1),
            '\n',
            ''
          )
        : '';
      blockContext = {
        tagName: sourceUnit.tagName,
        visibleText,
      };
      blockContextCache.set(sourceUnitKey, blockContext);
    }

    for (const run of exactRuns) {
      const text = sourceText.value.slice(run.sourceFrom, run.sourceTo);
      if (
        !text.trim() ||
        state.doc.textBetween(run.pmFrom, run.pmTo, '', '') !== text
      ) {
        continue;
      }
      const blockText =
        blockContext.visibleText && blockContext.visibleText !== text
          ? blockContext.visibleText
          : undefined;
      candidateDrafts.push({
        candidateId: `candidate-${candidateDrafts.length + 1}`,
        sourceUnitKey,
        tagName: blockContext.tagName,
        text,
        ...(blockText ? { blockText } : {}),
        target: {
          sourceKey: sourceText.key,
          from: run.sourceFrom,
          to: run.sourceTo,
          expectedText: text,
        },
      });
    }
  }

  return candidateDrafts;
}

const SEMANTIC_SECTION_TAGS = new Set([
  'article',
  'section',
  'main',
  'header',
  'footer',
  'aside',
  'nav',
]);
const SEMANTIC_LIST_TAGS = new Set(['ul', 'ol', 'dl']);
const SEMANTIC_LIST_ITEM_TAGS = new Set(['li', 'dt', 'dd']);
const SEMANTIC_TABLE_SECTION_TAGS = new Set(['thead', 'tbody', 'tfoot']);
const SEMANTIC_CONTENT_TAGS = new Set([
  'p',
  'para',
  'pre',
  'figcaption',
  'caption',
  'blockquote',
  'td',
  'th',
  ...SEMANTIC_LIST_ITEM_TAGS,
]);
const SEMANTIC_CONTAINER_TAGS = new Set([
  ...SEMANTIC_SECTION_TAGS,
  ...SEMANTIC_LIST_TAGS,
  ...SEMANTIC_TABLE_SECTION_TAGS,
  'table',
  'tr',
  'blockquote',
  'figure',
]);

function sourceAttributeValue(node: SourceNode, name: string) {
  return node.kind === 'element'
    ? node.attributes.find((attribute) => attribute.name === name)?.value
    : undefined;
}

function isMathSourceElement(node: SourceNode) {
  return (
    node.kind === 'element' &&
    sourceAttributeValue(node, 'data-type') === 'math'
  );
}

function isSemanticElement(node: SourceNode) {
  return (
    node.kind === 'element' &&
    (isMathSourceElement(node) ||
      /^h[1-6]$/.test(node.tagName) ||
      SEMANTIC_CONTENT_TAGS.has(node.tagName) ||
      SEMANTIC_CONTAINER_TAGS.has(node.tagName))
  );
}

function classifySemanticBlock(
  node: Extract<SourceNode, { kind: 'element' }>
): AiDocumentStructureBlockKind {
  if (isMathSourceElement(node)) return 'math';
  if (/^h[1-6]$/.test(node.tagName)) return 'heading';
  if (node.tagName === 'p' || node.tagName === 'para') return 'paragraph';
  if (SEMANTIC_LIST_TAGS.has(node.tagName)) return 'list';
  if (SEMANTIC_LIST_ITEM_TAGS.has(node.tagName)) return 'list-item';
  if (node.tagName === 'table') return 'table';
  if (SEMANTIC_TABLE_SECTION_TAGS.has(node.tagName)) return 'table-section';
  if (node.tagName === 'tr') return 'table-row';
  if (node.tagName === 'td' || node.tagName === 'th') return 'table-cell';
  if (node.tagName === 'blockquote') return 'quote';
  if (node.tagName === 'pre') return 'code';
  if (node.tagName === 'figcaption' || node.tagName === 'caption')
    return 'caption';
  if (node.tagName === 'figure') return 'figure';
  if (SEMANTIC_SECTION_TAGS.has(node.tagName)) return 'section';
  return 'other';
}

function collectSourceElementsInOrder(document: SourceDocument) {
  const elements: Array<Extract<SourceNode, { kind: 'element' }>> = [];
  const visited = new Set<string>();
  const visit = (key: string) => {
    if (visited.has(key)) return;
    visited.add(key);
    const node = document.nodes.get(key);
    if (!node) return;
    if (node.kind === 'element') elements.push(node);
    if (isSourceParentNode(node)) node.childKeys.forEach(visit);
  };
  visit(document.rootKey);
  return elements;
}

function nearestAncestorWithTag(
  document: SourceDocument,
  parents: ParentIndex,
  sourceKey: string,
  tagNames: ReadonlySet<string>
) {
  let key = parents.get(sourceKey);
  while (key) {
    const node = document.nodes.get(key);
    if (node?.kind === 'element' && tagNames.has(node.tagName)) return key;
    key = parents.get(key);
  }
  return undefined;
}

function boundedPositiveInteger(value: string | undefined) {
  if (!value || !/^\d+$/.test(value)) return undefined;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed > 0 && parsed <= 1_000
    ? parsed
    : undefined;
}

function createDocumentStructure(
  document: SourceDocument,
  parents: ParentIndex,
  candidateDrafts: readonly DocumentCandidateDraft[],
  budget: MutableContextBudget,
  limit: number
): AiDocumentStructure {
  const orderedElements = collectSourceElementsInOrder(document);
  const unitText = new Map<string, string>();
  candidateDrafts.forEach((candidate) => {
    const completeText = candidate.blockText?.trim();
    if (completeText) {
      unitText.set(candidate.sourceUnitKey, completeText);
      return;
    }
    const text = candidate.text.trim();
    if (!text) return;
    const existing = unitText.get(candidate.sourceUnitKey);
    unitText.set(
      candidate.sourceUnitKey,
      existing ? `${existing}${text}` : text
    );
  });

  const includedSourceKeys = new Set(unitText.keys());
  orderedElements.forEach((node) => {
    if (
      isMathSourceElement(node) &&
      !isInsideGeneratedSummary(document, parents, node.key)
    ) {
      includedSourceKeys.add(node.key);
    }
  });
  const headingContext: Array<{
    node: Extract<SourceNode, { kind: 'element' }>;
    level: number;
  }> = [];
  orderedElements.forEach((node) => {
    if (/^h[1-6]$/.test(node.tagName)) {
      const level = Number(node.tagName.slice(1));
      while (
        headingContext.length &&
        headingContext[headingContext.length - 1]!.level >= level
      ) {
        headingContext.pop();
      }
      headingContext.push({ node, level });
    }
    if (!includedSourceKeys.has(node.key)) return;
    headingContext.forEach(({ node: heading }) => {
      includedSourceKeys.add(heading.key);
      if (!unitText.has(heading.key)) {
        const headingText = collectNodeText(document, heading.key).trim();
        if (headingText) unitText.set(heading.key, headingText);
      }
    });
  });
  [...includedSourceKeys].forEach((sourceKey) => {
    let key = parents.get(sourceKey);
    while (key) {
      const node = document.nodes.get(key);
      if (node && isSemanticElement(node)) includedSourceKeys.add(key);
      key = parents.get(key);
    }
  });

  const blocks: AiDocumentStructureBlock[] = [];
  const blockIdsBySourceKey = new Map<string, string>();
  const headingStack: Array<{ blockId: string; level: number }> = [];
  const tableRowCounts = new Map<string, number>();
  let truncated = false;

  for (const node of orderedElements) {
    if (!includedSourceKeys.has(node.key)) continue;
    if (blocks.length >= limit) {
      truncated = true;
      budget.truncated = true;
      budget.truncatedSourceKeys.add(node.key);
      break;
    }

    const kind = classifySemanticBlock(node);
    const text = unitText.get(node.key);
    const latex =
      kind === 'math'
        ? sourceAttributeValue(node, 'data-latex') || ''
        : undefined;
    const contentCharacters = (text?.length || 0) + (latex?.length || 0);
    if (
      budget.usedContentCharacters + contentCharacters >
      budget.maxContentCharacters
    ) {
      truncated = true;
      budget.truncated = true;
      budget.truncatedSourceKeys.add(node.key);
      break;
    }
    budget.usedContentCharacters += contentCharacters;

    const blockId = `block-${blocks.length + 1}`;
    let parentSourceKey = parents.get(node.key);
    while (parentSourceKey && !blockIdsBySourceKey.has(parentSourceKey)) {
      parentSourceKey = parents.get(parentSourceKey);
    }
    const parentId = parentSourceKey
      ? blockIdsBySourceKey.get(parentSourceKey)
      : undefined;
    const level =
      kind === 'heading' ? Number(node.tagName.slice(1)) : undefined;
    if (level !== undefined) {
      while (
        headingStack.length &&
        headingStack[headingStack.length - 1]!.level >= level
      ) {
        headingStack.pop();
      }
    }
    const sectionPath = headingStack.map((heading) => heading.blockId);
    const block: AiDocumentStructureBlock = {
      blockId,
      kind,
      tagName: node.tagName,
      ...(parentId ? { parentId } : {}),
      ...(sectionPath.length ? { sectionPath } : {}),
      ...(text ? { text } : {}),
      ...(level !== undefined ? { level } : {}),
    };

    if (kind === 'list') {
      block.ordered = node.tagName === 'ol';
      block.depth =
        1 +
        (() => {
          let depth = 0;
          let key = parents.get(node.key);
          while (key) {
            const ancestor = document.nodes.get(key);
            if (
              ancestor?.kind === 'element' &&
              SEMANTIC_LIST_TAGS.has(ancestor.tagName)
            ) {
              depth += 1;
            }
            key = parents.get(key);
          }
          return depth;
        })();
    } else if (kind === 'list-item') {
      const listKey = nearestAncestorWithTag(
        document,
        parents,
        node.key,
        SEMANTIC_LIST_TAGS
      );
      if (listKey) {
        const list = document.nodes.get(listKey);
        block.ordered = list?.kind === 'element' && list.tagName === 'ol';
        let depth = 1;
        let ancestorKey = parents.get(listKey);
        while (ancestorKey) {
          const ancestor = document.nodes.get(ancestorKey);
          if (
            ancestor?.kind === 'element' &&
            SEMANTIC_LIST_TAGS.has(ancestor.tagName)
          ) {
            depth += 1;
          }
          ancestorKey = parents.get(ancestorKey);
        }
        block.depth = depth;
        if (list && isSourceParentNode(list)) {
          const itemKeys = list.childKeys.filter((key) => {
            const child = document.nodes.get(key);
            return (
              child?.kind === 'element' &&
              SEMANTIC_LIST_ITEM_TAGS.has(child.tagName)
            );
          });
          const itemIndex = itemKeys.indexOf(node.key);
          if (itemIndex >= 0) block.ordinal = itemIndex + 1;
        }
      }
    } else if (kind === 'table-row') {
      const tableKey = nearestAncestorWithTag(
        document,
        parents,
        node.key,
        new Set(['table'])
      );
      if (tableKey) {
        const rowIndex = (tableRowCounts.get(tableKey) || 0) + 1;
        tableRowCounts.set(tableKey, rowIndex);
        block.rowIndex = rowIndex;
      }
    } else if (kind === 'table-cell') {
      const rowKey = nearestAncestorWithTag(
        document,
        parents,
        node.key,
        new Set(['tr'])
      );
      const row = rowKey ? document.nodes.get(rowKey) : undefined;
      if (row && isSourceParentNode(row)) {
        const cells = row.childKeys.filter((key) => {
          const child = document.nodes.get(key);
          return (
            child?.kind === 'element' &&
            (child.tagName === 'td' || child.tagName === 'th')
          );
        });
        const columnIndex = cells.indexOf(node.key);
        if (columnIndex >= 0) block.columnIndex = columnIndex + 1;
      }
      block.header = node.tagName === 'th';
      const rowSpan = boundedPositiveInteger(
        sourceAttributeValue(node, 'rowspan')
      );
      const columnSpan = boundedPositiveInteger(
        sourceAttributeValue(node, 'colspan')
      );
      if (rowSpan && rowSpan > 1) block.rowSpan = rowSpan;
      if (columnSpan && columnSpan > 1) block.columnSpan = columnSpan;
    } else if (kind === 'math') {
      const display = sourceAttributeValue(node, 'data-display');
      block.display = display === 'block' ? 'block' : 'inline';
      block.latex = latex || '';
    }

    blocks.push(block);
    blockIdsBySourceKey.set(node.key, blockId);
    if (level !== undefined) headingStack.push({ blockId, level });
  }

  return {
    version: AI_DOCUMENT_STRUCTURE_VERSION,
    blocks,
    truncated,
  };
}

function createRetrievalChunks(
  candidateDrafts: readonly DocumentCandidateDraft[]
): AiRetrievalChunk[] {
  const targetCharacters = 1_200;
  const maxCharacters = 2_000;
  type ChunkDraft = {
    sourceUnitKey: string;
    tagName: string;
    text: string;
    candidateIds: string[];
  };
  const blocks: ChunkDraft[] = [];
  const blocksBySourceUnitKey = new Map<string, ChunkDraft>();
  const candidatesById = new Map(
    candidateDrafts.map((candidate) => [candidate.candidateId, candidate])
  );

  for (const candidate of candidateDrafts) {
    let block = blocksBySourceUnitKey.get(candidate.sourceUnitKey);
    if (!block) {
      block = {
        sourceUnitKey: candidate.sourceUnitKey,
        tagName: candidate.tagName,
        text: candidate.blockText || candidate.text,
        candidateIds: [],
      };
      blocks.push(block);
      blocksBySourceUnitKey.set(candidate.sourceUnitKey, block);
    }
    block.candidateIds.push(candidate.candidateId);
  }

  const boundedBlocks: ChunkDraft[] = [];
  const appendBoundedBlock = (
    block: ChunkDraft,
    text: string,
    candidateIds: string[]
  ) => {
    boundedBlocks.push({ ...block, text, candidateIds });
  };
  for (const block of blocks) {
    if (block.text.length <= maxCharacters) {
      boundedBlocks.push(block);
      continue;
    }
    let text = '';
    let candidateIds: string[] = [];
    const flush = () => {
      if (text) {
        appendBoundedBlock(block, text, candidateIds);
        text = '';
        candidateIds = [];
      }
    };
    for (const candidateId of block.candidateIds) {
      const candidateText = candidatesById.get(candidateId)?.text.trim();
      if (!candidateText) {
        continue;
      }
      if (candidateText.length > maxCharacters) {
        flush();
        for (
          let offset = 0;
          offset < candidateText.length;
          offset += maxCharacters
        ) {
          appendBoundedBlock(
            block,
            candidateText.slice(offset, offset + maxCharacters),
            [candidateId]
          );
        }
        continue;
      }
      const separator = text ? '\n' : '';
      if (
        text.length + separator.length + candidateText.length >
        maxCharacters
      ) {
        flush();
      }
      text += `${text ? '\n' : ''}${candidateText}`;
      candidateIds.push(candidateId);
    }
    flush();
  }

  const windows: Array<{
    tagName: string;
    text: string;
    candidateIds: string[];
    sourceUnitCount: number;
  }> = [];
  for (const block of boundedBlocks) {
    const current = windows.at(-1);
    if (
      current &&
      !/^h[1-6]$/.test(block.tagName) &&
      current.text.length + 1 + block.text.length <= targetCharacters
    ) {
      current.text += `\n${block.text}`;
      current.candidateIds.push(...block.candidateIds);
      current.sourceUnitCount += 1;
      if (current.tagName !== block.tagName) {
        current.tagName = 'section';
      }
      continue;
    }
    windows.push({
      tagName: block.tagName,
      text: block.text,
      candidateIds: [...block.candidateIds],
      sourceUnitCount: 1,
    });
  }

  return windows.map(({ sourceUnitCount, ...window }, index) => ({
    chunkId: `retrieval-chunk-${index + 1}`,
    tagName: sourceUnitCount > 1 ? 'section' : window.tagName,
    text: window.text,
    candidateIds: window.candidateIds,
  }));
}

function createDocumentEditCandidates(
  candidateDrafts: readonly DocumentCandidateDraft[],
  budget: MutableContextBudget,
  limit: number,
  selectedCandidateIds?: ReadonlySet<string>
) {
  const selectedDrafts = selectedCandidateIds
    ? candidateDrafts.filter((candidate) =>
        selectedCandidateIds.has(candidate.candidateId)
      )
    : candidateDrafts;
  let truncated = false;

  /*
   * Exact candidate text is the trusted edit index. Reserve budget for every
   * candidate before adding optional block context; otherwise repeated
   * blockText from inline-heavy documents can hide later source text and make
   * a complete document-wide replacement impossible.
   */
  const candidates: AiDocumentEditCandidate[] = [];
  for (const draft of selectedDrafts) {
    if (candidates.length >= limit) {
      truncated = true;
      budget.truncated = true;
      budget.truncatedSourceKeys.add(draft.target.sourceKey);
      break;
    }
    if (
      budget.usedContentCharacters + draft.text.length >
      budget.maxContentCharacters
    ) {
      truncated = true;
      budget.truncated = true;
      budget.truncatedSourceKeys.add(draft.target.sourceKey);
      break;
    }
    budget.usedContentCharacters += draft.text.length;
    candidates.push({
      candidateId: draft.candidateId,
      tagName: draft.tagName,
      text: draft.text,
      target: draft.target,
    });
  }

  if (!truncated && candidates.length === selectedDrafts.length) {
    selectedDrafts.forEach((draft, index) => {
      if (!draft.blockText) {
        return;
      }
      if (
        budget.usedContentCharacters + draft.blockText.length >
        budget.maxContentCharacters
      ) {
        budget.truncated = true;
        return;
      }
      budget.usedContentCharacters += draft.blockText.length;
      candidates[index] = {
        ...candidates[index]!,
        blockText: draft.blockText,
      };
    });
  }

  return { candidates, truncated };
}

function getSynchronizedSourceState(state: EditorState | undefined) {
  const sourceState = getLunarSourceState(state);
  if (!state || !sourceState) {
    return unavailable(
      'source-state-unavailable',
      'Lunar source state is not available for this editor state.'
    );
  }
  if (sourceState.status !== 'synchronized') {
    return unavailable(
      'source-not-synchronized',
      `Lunar source state is ${sourceState.status}; AI context requires synchronized source.`
    );
  }
  if (sourceState.sourceMap.sourceRevision !== sourceState.document.revision) {
    return unavailable(
      'source-map-stale',
      'The SourceMap revision does not match the SourceDocument revision.'
    );
  }
  return { state, sourceState };
}

function createActiveDataTypeTagSelectionState(state: EditorState) {
  const nodePosition = getLunarActiveDataTypeTagPosition(state);
  if (nodePosition === null) {
    return undefined;
  }
  const node = state.doc.nodeAt(nodePosition);
  if (!node) {
    return undefined;
  }
  return state.apply(
    state.tr.setSelection(NodeSelection.create(state.doc, nodePosition))
  );
}

export function createAiRetrievalCatalog(
  state: EditorState | undefined
): AiRetrievalCatalogResult {
  const synchronized = getSynchronizedSourceState(state);
  if ('ok' in synchronized) {
    return synchronized;
  }
  const parents = createParentIndex(synchronized.sourceState.document);
  const candidates = collectDocumentEditCandidateDrafts(
    synchronized.state,
    synchronized.sourceState.document,
    parents
  );
  return {
    ok: true,
    value: {
      baseVersion: {
        generation: synchronized.sourceState.sourceGeneration,
        revision: synchronized.sourceState.document.revision,
      },
      totalCandidateCount: candidates.length,
      totalCandidateCharacters: candidates.reduce(
        (total, candidate) => total + candidate.text.length,
        0
      ),
      chunks: createRetrievalChunks(candidates),
    },
  };
}

function createNodeSelectionContext(
  state: EditorState,
  document: SourceDocument
) {
  const selection = state.selection as NodeSelection;
  if (
    selection.node.type.name === 'math_inline' ||
    selection.node.type.name === 'math_block'
  ) {
    return createMathSelectionContext(document, selection.node);
  }
  const directSourceKey = selection.node.attrs?.sourceKey;
  const sourceKey =
    typeof directSourceKey === 'string' && directSourceKey
      ? directSourceKey
      : findPmAncestorSourceKey(state, selection.from);
  const node = sourceKey ? document.nodes.get(sourceKey) : undefined;
  if (!sourceKey || !node) {
    return unavailable(
      'selection-unmapped',
      'The selected ProseMirror node has no SourceDocument identity.'
    );
  }
  return {
    sourceKey,
    selection: {
      kind: 'node' as const,
      sourceKey,
      expectedKind: node.kind,
      ...(node.kind === 'element' ? { expectedTagName: node.tagName } : {}),
    },
  };
}

function createMathSelectionContext(
  document: SourceDocument,
  pmNode: ProseMirrorNode
):
  | { selection: AiSelectionContext; sourceKey: string }
  | AiEditorContextUnavailable {
  const target = createMathNodeAnchor(document, pmNode);
  if (!target) {
    return unavailable(
      'selection-source-mismatch',
      'The selected math node does not match its synchronized source element.'
    );
  }
  return {
    sourceKey: target.sourceKey,
    selection: { kind: 'math', target },
  };
}

function createMathNodeAnchor(
  document: SourceDocument,
  pmNode: ProseMirrorNode
): AiMathNodeAnchor | undefined {
  const sourceKey =
    typeof pmNode.attrs?.sourceKey === 'string' ? pmNode.attrs.sourceKey : '';
  const sourceNode = sourceKey ? document.nodes.get(sourceKey) : undefined;
  const display = pmNode.type.name === 'math_inline' ? 'inline' : 'block';
  const tagName = display === 'inline' ? 'span' : 'p';
  const latex =
    typeof pmNode.attrs?.latex === 'string' ? pmNode.attrs.latex : '';
  if (!sourceKey || sourceNode?.kind !== 'element') {
    return undefined;
  }
  const attributes = new Map(
    sourceNode.attributes.map((attribute) => [attribute.name, attribute.value])
  );
  if (
    sourceNode.tagName !== tagName ||
    attributes.get('data-type') !== 'math' ||
    attributes.get('data-display') !== display ||
    (attributes.get('data-latex') || '') !== latex
  ) {
    return undefined;
  }
  return {
    sourceKey,
    expectedTagName: tagName,
    expectedDisplay: display,
    expectedLatex: latex,
  };
}

function createMathEditCandidates(
  state: EditorState,
  document: SourceDocument,
  includeDocumentScope: boolean
) {
  const documentScope = state.selection.empty && includeDocumentScope;
  if (state.selection.empty && !documentScope) {
    return { candidates: [] as AiMathEditCandidate[], truncated: false };
  }
  const candidates: AiMathEditCandidate[] = [];
  const from = documentScope ? 0 : state.selection.from;
  const to = documentScope ? state.doc.content.size : state.selection.to;
  state.doc.nodesBetween(from, to, (node, position) => {
    if (candidates.length > AI_MAX_EDIT_OPERATIONS) {
      return false;
    }
    if (
      (node.type.name !== 'math_inline' && node.type.name !== 'math_block') ||
      position < from ||
      position + node.nodeSize > to
    ) {
      return;
    }
    const target = createMathNodeAnchor(document, node);
    if (!target) {
      return;
    }
    candidates.push({
      candidateId: `math-candidate-${candidates.length + 1}`,
      display: target.expectedDisplay,
      latex: target.expectedLatex,
      target,
    });
  });
  return {
    candidates: candidates.slice(0, AI_MAX_EDIT_OPERATIONS),
    truncated: candidates.length > AI_MAX_EDIT_OPERATIONS,
  };
}

function createAncestors(
  document: SourceDocument,
  parents: ParentIndex,
  focusKey: string
) {
  const keys: string[] = [];
  let key = parents.get(focusKey);
  while (key && key !== document.rootKey) {
    keys.push(key);
    key = parents.get(key);
  }
  return keys
    .reverse()
    .flatMap(
      (ancestorKey) =>
        createNodeContext(document, parents, ancestorKey, false) || []
    );
}

function createNearbyNodes(
  document: SourceDocument,
  parents: ParentIndex,
  focusKey: string,
  siblingCount: number,
  budget: MutableContextBudget
) {
  if (!siblingCount) {
    return [];
  }
  const parentKey = parents.get(focusKey);
  const parent = parentKey ? document.nodes.get(parentKey) : undefined;
  if (!parent || !isSourceParentNode(parent)) {
    return [];
  }
  const focusIndex = parent.childKeys.indexOf(focusKey);
  if (focusIndex < 0) {
    return [];
  }
  const before = parent.childKeys
    .slice(0, focusIndex)
    .filter((key) => isUsefulNearbyNode(document.nodes.get(key)))
    .slice(-siblingCount);
  const after = parent.childKeys
    .slice(focusIndex + 1)
    .filter((key) => isUsefulNearbyNode(document.nodes.get(key)))
    .slice(0, siblingCount);
  const contexts: AiSourceNodeContext[] = [];
  [...before, ...after].forEach((key) => {
    if (budget.usedContentCharacters >= budget.maxContentCharacters) {
      budget.truncated = true;
      budget.truncatedSourceKeys.add(key);
      budget.omittedNearbyNodeCount += 1;
      return;
    }
    const context = createNodeContext(document, parents, key, true, budget);
    if (context) {
      contexts.push(context);
    }
  });
  return contexts;
}

function createOutline(
  document: SourceDocument,
  parents: ParentIndex,
  limit: number,
  budget: MutableContextBudget
) {
  const items: AiDocumentOutlineItem[] = [];
  let truncated = false;
  const visited = new Set<string>();
  const visit = (key: string) => {
    if (visited.has(key)) {
      return;
    }
    if (budget.usedContentCharacters >= budget.maxContentCharacters) {
      budget.truncated = true;
      truncated = true;
      return;
    }
    visited.add(key);
    const node = document.nodes.get(key);
    if (!node) {
      return;
    }
    if (isInsideGeneratedSummary(document, parents, key)) {
      return;
    }
    if (node.kind === 'element' && /^h[1-6]$/.test(node.tagName)) {
      if (items.length >= limit) {
        truncated = true;
        return;
      }
      const title = takeBudgetedContent(
        budget,
        node.key,
        collectNodeText(document, node.key).trim()
      );
      if (title === undefined) {
        truncated = true;
        return;
      }
      items.push({
        sourceKey: node.key,
        level: Number(node.tagName.slice(1)),
        title,
      });
    }
    if (isSourceParentNode(node)) {
      node.childKeys.forEach(visit);
    }
  };
  visit(document.rootKey);
  return { items, truncated };
}

export function createAiEditorContext(
  state: EditorState | undefined,
  options: CreateAiEditorContextOptions = {}
): AiEditorContextResult {
  const synchronized = getSynchronizedSourceState(state);
  if ('ok' in synchronized) {
    return synchronized;
  }
  const { sourceState } = synchronized;

  if (
    (options.retrievedChunkIds ||
      options.literalReplacement !== undefined ||
      options.literalFormatting !== undefined) &&
    !options.retrievalBaseVersion
  ) {
    return unavailable(
      'retrieval-version-stale',
      'Retrieved context requires the SourceDocument version used to build the retrieval catalog.'
    );
  }
  if (
    options.retrievalBaseVersion &&
    (options.retrievalBaseVersion.generation !== sourceState.sourceGeneration ||
      options.retrievalBaseVersion.revision !== sourceState.document.revision)
  ) {
    return unavailable(
      'retrieval-version-stale',
      'The SourceDocument changed after the retrieval catalog was built.'
    );
  }

  const parents = createParentIndex(sourceState.document);
  if (!state)
    return unavailable(
      'editor-state-unavailable',
      'Editor state is not available.'
    );
  const contextState =
    options.selectionScope === 'document'
      ? state
      : createActiveDataTypeTagSelectionState(state) || state;
  const selectionResult =
    options.selectionScope === 'document'
      ? { selection: { kind: 'none' } as const, sourceKey: undefined }
      : contextState.selection instanceof TextSelection
      ? createTextSelectionContext(contextState, sourceState.document, parents)
      : contextState.selection instanceof NodeSelection
      ? createNodeSelectionContext(contextState, sourceState.document)
      : unavailable(
          'selection-not-supported',
          `Selection type ${contextState.selection.constructor.name} is not supported.`
        );
  if ('ok' in selectionResult) {
    return selectionResult;
  }

  const budget: MutableContextBudget = {
    maxContentCharacters: normalizeContentLimit(options.maxContentCharacters),
    usedContentCharacters: 0,
    truncated: false,
    omittedNearbyNodeCount: 0,
    truncatedSourceKeys: new Set<string>(),
  };
  const focusKey = selectionResult.sourceKey
    ? findNearestMappedBlockKey(
        contextState,
        sourceState.document,
        parents,
        selectionResult.sourceKey
      )
    : undefined;
  const context: AiEditorContext = {
    selection: selectionResult.selection,
  };
  if (options.includeNodeCandidates) {
    const catalog = createNodeCatalog(contextState, Math.min(20000, budget.maxContentCharacters));
    context.nodeCandidates = catalog.nodes;
    context.nodeCandidatesTruncated = catalog.truncated;
    budget.usedContentCharacters += catalog.usedCharacters;
  }
  if (selectionResult.selection.kind !== 'math') {
    const mathCandidateResult = createMathEditCandidates(
      contextState,
      sourceState.document,
      Boolean(
        selectionResult.selection.kind === 'none' &&
          options.includeDocumentMathCandidates
      )
    );
    if (mathCandidateResult.candidates.length) {
      context.mathEditCandidates = mathCandidateResult.candidates;
      context.mathEditCandidatesTruncated = mathCandidateResult.truncated;
    }
  }
  const selectedNodeSourceKey =
    selectionResult.selection.kind === 'node'
      ? selectionResult.selection.sourceKey
      : undefined;
  const documentCandidateDrafts =
    options.includeDocumentEditCandidates ||
    options.includeDocumentStructure ||
    selectedNodeSourceKey
      ? collectDocumentEditCandidateDrafts(
          synchronized.state,
          sourceState.document,
          parents
        )
      : undefined;
  let retrievedCandidateIds: ReadonlySet<string> | undefined;
  if (options.retrievedChunkIds) {
    const chunks = createRetrievalChunks(documentCandidateDrafts || []);
    const chunksById = new Map(chunks.map((chunk) => [chunk.chunkId, chunk]));
    const selectedIds = new Set<string>();
    for (const chunkId of options.retrievedChunkIds) {
      const chunk = chunksById.get(chunkId);
      if (!chunk) {
        return unavailable(
          'retrieval-chunk-not-found',
          `Retrieved chunk ${chunkId} does not exist in the current SourceDocument.`
        );
      }
      chunk.candidateIds.forEach((candidateId) => selectedIds.add(candidateId));
    }
    retrievedCandidateIds = selectedIds;
  }
  if (
    options.includeDocumentStructure &&
    selectionResult.selection.kind === 'none'
  ) {
    context.documentStructure = createDocumentStructure(
      sourceState.document,
      parents,
      retrievedCandidateIds
        ? (documentCandidateDrafts || []).filter((candidate) =>
            retrievedCandidateIds!.has(candidate.candidateId)
          )
        : documentCandidateDrafts || [],
      budget,
      Math.min(
        normalizeLimit(
          options.maxDocumentStructureBlocks,
          AI_MAX_DOCUMENT_STRUCTURE_BLOCKS
        ),
        AI_MAX_DOCUMENT_STRUCTURE_BLOCKS
      )
    );
  }
  if (options.includeDocumentEditCandidates || selectedNodeSourceKey) {
    const candidateDrafts = selectedNodeSourceKey
      ? (documentCandidateDrafts || []).filter((candidate) =>
          isDescendantOf(
            parents,
            candidate.sourceUnitKey,
            selectedNodeSourceKey
          )
        )
      : documentCandidateDrafts || [];
    let selectedCandidateIds: ReadonlySet<string> | undefined;
    const literalReplacement = options.literalReplacement;
    const literalFormatting = options.literalFormatting;
    const literalMatchText =
      literalReplacement?.matchText ?? literalFormatting?.matchText;
    if (literalMatchText !== undefined) {
      if (literalFormatting?.targetScope === 'containing-blocks') {
        const matchingSourceUnitKeys = new Set(
          candidateDrafts
            .filter((candidate) =>
              (candidate.blockText || candidate.text).includes(literalMatchText)
            )
            .map((candidate) => candidate.sourceUnitKey)
        );
        selectedCandidateIds = new Set(
          candidateDrafts
            .filter((candidate) =>
              matchingSourceUnitKeys.has(candidate.sourceUnitKey)
            )
            .map((candidate) => candidate.candidateId)
        );
      } else {
        selectedCandidateIds = new Set(
          candidateDrafts
            .filter((candidate) => candidate.text.includes(literalMatchText))
            .map((candidate) => candidate.candidateId)
        );
      }
    } else if (options.retrievedChunkIds) {
      selectedCandidateIds = retrievedCandidateIds;
    }
    const candidateResult = createDocumentEditCandidates(
      candidateDrafts,
      budget,
      Math.min(
        normalizeLimit(
          options.maxDocumentEditCandidates,
          selectedNodeSourceKey
            ? AI_MAX_EDIT_OPERATIONS
            : AI_MAX_DOCUMENT_EDIT_CANDIDATES
        ),
        selectedNodeSourceKey
          ? AI_MAX_EDIT_OPERATIONS
          : AI_MAX_DOCUMENT_EDIT_CANDIDATES
      ),
      selectedCandidateIds
    );
    context.editCandidates = candidateResult.candidates;
    context.editCandidatesTruncated =
      candidateResult.truncated ||
      Boolean(
        options.retrievedChunkIds &&
          literalReplacement === undefined &&
          literalFormatting === undefined
      );
    if (
      literalReplacement !== undefined &&
      context.editCandidatesTruncated === false
    ) {
      context.editCandidatesCompleteForLiteral = { ...literalReplacement };
    }
    if (
      literalFormatting !== undefined &&
      context.editCandidatesTruncated === false
    ) {
      context.editCandidatesCompleteForLiteralFormatting = {
        matchText: literalFormatting.matchText,
        targetScope: literalFormatting.targetScope,
        addTags: [...literalFormatting.addTags],
        removeTags: [...literalFormatting.removeTags],
      };
    }
  }
  if (focusKey) {
    context.focusNode = createNodeContext(
      sourceState.document,
      parents,
      focusKey,
      true,
      budget
    );
    context.ancestors = createAncestors(
      sourceState.document,
      parents,
      focusKey
    );
    context.nearbyNodes = createNearbyNodes(
      sourceState.document,
      parents,
      focusKey,
      normalizeLimit(options.nearbySiblingCount, 1),
      budget
    );
  }
  if (options.includeOutline) {
    const outline = createOutline(
      sourceState.document,
      parents,
      normalizeLimit(options.maxOutlineItems, 100),
      budget
    );
    context.outline = outline.items;
    context.outlineTruncated = outline.truncated;
  }
  context.budget = freezeContextBudget(budget);

  return {
    ok: true,
    value: {
      baseVersion: {
        generation: sourceState.sourceGeneration,
        revision: sourceState.document.revision,
      },
      context,
    },
  };
}
