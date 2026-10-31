import {
  Fragment,
  type Node as ProseMirrorNode,
} from 'prosemirror-model';
import { NodeSelection, TextSelection, type Transaction } from 'prosemirror-state';
import { Transform } from 'prosemirror-transform';
import {
  projectLunarSourceDocument,
  serializeLunarFragment,
} from '../schema';
import { isGeneratedContainerParagraph } from '../schema/generated-container';
import {
  createInsertedSourceKey,
  createSourceNodeMapOverlay,
  findSourceParentKey,
  getSourceNode,
  getSourceParentNode,
  isSourceParentNode,
  type SourceAttribute,
  type SourceDocument,
  type SourceElementNode,
  type SourceNode,
} from './model';
import {
  applySourceMutationBatch,
  createReplaceNodesMutation,
  createSourceMutationBatch,
} from './mutation';
import { parseSourceHtml } from './parser';
import {
  findLunarSourceElementRange,
  replaceLunarSourceMapSubtree,
  type LunarSourceMap,
} from './source-map';
import { SourceMutationStep } from './source-mutation-step';

export type StructuralTransactionCompileFailure = {
  code:
    | 'structural-parent-not-found'
    | 'structural-projection-mismatch'
    | 'structural-range-not-found'
    | 'structural-source-import-failed';
  message: string;
};

export type StructuralTransactionCompileResult =
  | { kind: 'compiled'; transaction: Transaction; operationId: string }
  | ({ kind: 'unsupported'; transaction: Transaction } & StructuralTransactionCompileFailure);

export type StructuralTransactionCompileOptions = {
  canonicalizeSourceUnitKey?: string;
  operationId?: string;
};

type ChildPosition = {
  index: number;
  node: ProseMirrorNode;
  from: number;
  to: number;
};

type IntendedNodeSelection = {
  from: number;
  nodeType: string;
  sourceKey?: string;
};

type IntendedTextSelectionPoint = {
  fallbackPosition: number;
  offset: number;
  sourceKey?: string;
};

type IntendedTextSelection = {
  anchor: IntendedTextSelectionPoint;
  head: IntendedTextSelectionPoint;
};

function createReservedSourceKey(
  document: SourceDocument,
  kind: string,
  reserved: Set<string>,
) {
  const key = createInsertedSourceKey(document, kind, reserved);
  reserved.add(key);
  return key;
}

function planStructuralSourceKeys(
  doc: ProseMirrorNode,
  sourceDocument: SourceDocument,
  affectedFrom: number,
  affectedTo: number,
) {
  const transform = new Transform(doc);
  const seen = new Set<string>();
  const reserved = new Set<string>();

  doc.descendants((node, position) => {
    const overlapsAffectedRange = (
      position < affectedTo &&
      position + node.nodeSize > affectedFrom
    );
    if (!overlapsAffectedRange) {
      return false;
    }
    if (node.isText || isGeneratedContainerParagraph(node)) {
      return undefined;
    }
    if (!Object.prototype.hasOwnProperty.call(node.attrs || {}, 'sourceKey')) {
      return undefined;
    }

    const currentKey = typeof node.attrs.sourceKey === 'string'
      ? node.attrs.sourceKey
      : '';
    const canRetainKey = (
      Boolean(currentKey) &&
      sourceDocument.nodes.has(currentKey) &&
      !seen.has(currentKey)
    );
    if (canRetainKey) {
      seen.add(currentKey);
      return undefined;
    }

    const sourceKey = createReservedSourceKey(
      sourceDocument,
      node.type.name,
      reserved,
    );
    const htmlAttrs = { ...(node.attrs.htmlAttrs || {}) };
    if (currentKey && seen.has(currentKey)) {
      delete htmlAttrs.id;
    }
    transform.setNodeMarkup(position, node.type, {
      ...node.attrs,
      htmlAttrs,
      sourceKey,
    }, node.marks);
    seen.add(sourceKey);
    return undefined;
  });

  return transform;
}

function collectChangedOldPositions(transaction: Transaction) {
  const positions = new Set<number>();
  transaction.steps.forEach((step) => {
    step.getMap().forEach((oldFrom, oldTo) => {
      const samples = oldFrom < oldTo
        ? [oldFrom - 1, oldFrom, oldFrom + 1, oldTo - 1, oldTo, oldTo + 1]
        : [oldFrom - 1, oldFrom, oldFrom + 1];
      samples.forEach((position) => {
        positions.add(Math.max(0, Math.min(position, transaction.before.content.size)));
      });
    });
  });
  return Array.from(positions);
}

function findClosestSourceBlockKey(doc: ProseMirrorNode, position: number) {
  const resolved = doc.resolve(position);
  for (let depth = resolved.depth; depth > 0; depth -= 1) {
    const node = resolved.node(depth);
    const sourceKey = node.attrs?.sourceKey;
    if (
      node.isBlock &&
      typeof sourceKey === 'string' &&
      sourceKey
    ) {
      return sourceKey;
    }
  }
  return undefined;
}

function findProjectedNodeBySourceKey(doc: ProseMirrorNode, sourceKey: string) {
  let result: ProseMirrorNode | undefined;
  doc.descendants((node) => {
    if (result) return false;
    if (node.attrs?.sourceKey === sourceKey) {
      result = node;
      return false;
    }
    return undefined;
  });
  return result;
}

function getSourceAncestorPath(document: SourceDocument, key: string) {
  const path = [key];
  let current = key;
  while (current !== document.rootKey) {
    const parent = findSourceParentKey(document, current);
    if (!parent) {
      return [];
    }
    path.unshift(parent);
    current = parent;
  }
  return path;
}

function sameOwnBlockContent(
  before: ProseMirrorNode,
  after: ProseMirrorNode,
): boolean {
  if (before === after) {
    return true;
  }
  if (!before.sameMarkup(after)) {
    return false;
  }
  if (before.isLeaf || after.isLeaf) {
    return before.eq(after);
  }
  // Nested source blocks are handled by their own affected ranges (including
  // blocks between the sampled boundaries of a deletion). Retain generated
  // paragraphs, which represent this block's own inline content.
  const isOwnContent = (node: ProseMirrorNode) => (
    !node.isBlock || !node.attrs?.sourceKey
  );
  const beforeChildren = before.content.content.filter(
    isOwnContent,
  );
  const afterChildren = after.content.content.filter(
    isOwnContent,
  );
  if (beforeChildren.length !== afterChildren.length) {
    return false;
  }
  for (let index = 0; index < beforeChildren.length; index += 1) {
    if (!sameOwnBlockContent(
      beforeChildren[index],
      afterChildren[index],
    )) {
      return false;
    }
  }
  return true;
}

function removeUnchangedAffectedAncestors(
  transaction: Transaction,
  document: SourceDocument,
  affectedKeys: readonly string[],
) {
  // Boundary samples may resolve to an unchanged wrapper around the actual edit.
  return affectedKeys.filter((key) => {
    const isAncestorOfAffectedNode = affectedKeys.some((candidate) => (
      candidate !== key && getSourceAncestorPath(document, candidate).includes(key)
    ));
    if (!isAncestorOfAffectedNode) {
      return true;
    }

    const beforeNode = findProjectedNodeBySourceKey(transaction.before, key);
    const afterNode = findProjectedNodeBySourceKey(transaction.doc, key);
    // Matching wrapper attributes alone do not mean it is unchanged: a batch
    // can edit the ancestor's own text as well as a nested affected block.
    return !beforeNode || !afterNode || !sameOwnBlockContent(
      beforeNode,
      afterNode,
    );
  });
}

function findStableParentKey(
  document: SourceDocument,
  affectedKeys: readonly string[],
) {
  const parentPaths = affectedKeys.map((key) => {
    const parent = findSourceParentKey(document, key);
    return parent ? getSourceAncestorPath(document, parent) : [];
  });
  if (parentPaths.some((path) => !path.length)) {
    return undefined;
  }
  const shortestLength = Math.min(...parentPaths.map((path) => path.length));
  let stableParent = document.rootKey;
  for (let index = 0; index < shortestLength; index += 1) {
    const candidate = parentPaths[0][index];
    if (parentPaths.every((path) => path[index] === candidate)) {
      stableParent = candidate;
    } else {
      break;
    }
  }
  return stableParent;
}

function findDirectChildUnderParent(
  document: SourceDocument,
  parentKey: string,
  descendantKey: string,
) {
  let current = descendantKey;
  while (current !== parentKey) {
    const parent = findSourceParentKey(document, current);
    if (!parent) {
      return undefined;
    }
    if (parent === parentKey) {
      return current;
    }
    current = parent;
  }
  return undefined;
}

function findProjectedParent(
  doc: ProseMirrorNode,
  sourceDocument: SourceDocument,
  parentKey: string,
) {
  if (parentKey === sourceDocument.rootKey) {
    return { node: doc, contentFrom: 0 };
  }
  let result: { node: ProseMirrorNode; contentFrom: number } | undefined;
  doc.descendants((node, position) => {
    if (result) return false;
    if (node.attrs?.sourceKey === parentKey) {
      result = { node, contentFrom: position + 1 };
      return false;
    }
    return undefined;
  });
  return result;
}

function collectDirectChildPositions(
  parent: ProseMirrorNode,
  contentFrom: number,
) {
  const children: ChildPosition[] = [];
  parent.forEach((node, offset, index) => {
    const from = contentFrom + offset;
    children.push({ index, node, from, to: from + node.nodeSize });
  });
  return children;
}

function selectReplacementChildren(
  children: readonly ChildPosition[],
  newFrom: number,
  newTo: number,
  affectedKeys: ReadonlySet<string>,
) {
  const selectedIndexes = children
    .filter((child) => (
      (child.from < newTo && child.to > newFrom) ||
      affectedKeys.has(child.node.attrs?.sourceKey)
    ))
    .map((child) => child.index);
  if (!selectedIndexes.length) {
    return [];
  }
  const first = Math.min(...selectedIndexes);
  const last = Math.max(...selectedIndexes);
  return children.slice(first, last + 1).map((child) => child.node);
}

function getContiguousChildRange(
  children: readonly ChildPosition[],
  sourceKeys: ReadonlySet<string>,
) {
  const indexes = children
    .filter((child) => sourceKeys.has(child.node.attrs?.sourceKey))
    .map((child) => child.index);
  if (!indexes.length) {
    return undefined;
  }
  const first = Math.min(...indexes);
  const last = Math.max(...indexes);
  return {
    from: children[first].from,
    to: children[last].to,
    nodes: children.slice(first, last + 1).map((child) => child.node),
  };
}

function createStructuralProjectionDocument(
  document: SourceDocument,
  stableParentKey: string,
  replacementChildKeys: readonly string[],
  limitToReplacementChildren: boolean,
): SourceDocument {
  const root = getSourceParentNode(document, document.rootKey);
  const replacements = new Map<string, SourceNode>([[root.key, {
    ...root,
    childKeys: stableParentKey === root.key ? [...replacementChildKeys] : [stableParentKey],
  }]]);
  if (limitToReplacementChildren && stableParentKey !== root.key) {
    const parent = getSourceParentNode(document, stableParentKey);
    replacements.set(parent.key, { ...parent, childKeys: [...replacementChildKeys] });
  }
  return {
    ...document,
    nodes: createSourceNodeMapOverlay(document.nodes, replacements),
  };
}

function collectSourceSubtreeKeys(
  document: SourceDocument,
  rootKeys: Iterable<string>,
) {
  const collected = new Set<string>();
  const pending = Array.from(rootKeys);
  while (pending.length) {
    const key = pending.pop()!;
    if (collected.has(key)) {
      continue;
    }
    const node = document.nodes.get(key);
    if (!node) {
      continue;
    }
    collected.add(key);
    if (isSourceParentNode(node)) {
      pending.push(...node.childKeys);
    }
  }
  return collected;
}

function getStableParentProjectionPlacement(
  currentDoc: ProseMirrorNode,
  projectionDoc: ProseMirrorNode,
  sourceDocument: SourceDocument,
  stableParentKey: string,
  previousChildKeys: ReadonlySet<string>,
  nextChildKeys: ReadonlySet<string>,
) {
  const currentParent = findProjectedParent(
    currentDoc,
    sourceDocument,
    stableParentKey,
  );
  const projectedParent = findProjectedParent(
    projectionDoc,
    sourceDocument,
    stableParentKey,
  );
  if (!currentParent || !projectedParent) {
    return { matches: false, positionOffset: 0 };
  }

  const currentChildren = collectDirectChildPositions(
    currentParent.node,
    currentParent.contentFrom,
  );
  const projectedChildren = collectDirectChildPositions(
    projectedParent.node,
    projectedParent.contentFrom,
  );
  if (!nextChildKeys.size) {
    const hasRemovedChild = [...currentChildren, ...projectedChildren].some(
      (child) => previousChildKeys.has(child.node.attrs?.sourceKey),
    );
    return { matches: !hasRemovedChild, positionOffset: 0 };
  }

  let currentRange = getContiguousChildRange(currentChildren, nextChildKeys);
  let projectedRange = getContiguousChildRange(projectedChildren, nextChildKeys);
  if (
    (!currentRange || !projectedRange) &&
    [...currentChildren, ...projectedChildren].some(
      (child) => isGeneratedContainerParagraph(child.node),
    )
  ) {
    currentRange = {
      from: currentParent.contentFrom,
      to: currentParent.contentFrom + currentParent.node.content.size,
      nodes: currentChildren.map((child) => child.node),
    };
    projectedRange = {
      from: projectedParent.contentFrom,
      to: projectedParent.contentFrom + projectedParent.node.content.size,
      nodes: projectedChildren.map((child) => child.node),
    };
  }
  if (!currentRange || !projectedRange) {
    return { matches: false, positionOffset: 0 };
  }
  return {
    matches: Fragment.fromArray(currentRange.nodes).eq(
      Fragment.fromArray(projectedRange.nodes),
    ),
    positionOffset: currentRange.from - projectedRange.from,
  };
}

function reconcileStableParentProjection(
  transform: Transform,
  projectionDoc: ProseMirrorNode,
  sourceDocument: SourceDocument,
  stableParentKey: string,
  previousChildKeys: ReadonlySet<string>,
  nextChildKeys: ReadonlySet<string>,
) {
  const currentParent = findProjectedParent(
    transform.doc,
    sourceDocument,
    stableParentKey,
  );
  const projectedParent = findProjectedParent(
    projectionDoc,
    sourceDocument,
    stableParentKey,
  );
  if (!currentParent || !projectedParent) {
    return false;
  }

  const currentChildren = collectDirectChildPositions(
    currentParent.node,
    currentParent.contentFrom,
  );
  const projectedChildren = collectDirectChildPositions(
    projectedParent.node,
    projectedParent.contentFrom,
  );
  let currentRange = getContiguousChildRange(
    currentChildren,
    new Set([...previousChildKeys, ...nextChildKeys]),
  );
  let projectedRange = getContiguousChildRange(
    projectedChildren,
    nextChildKeys,
  );
  if (
    (!currentRange || !projectedRange) &&
    [...currentChildren, ...projectedChildren].some(
      (child) => isGeneratedContainerParagraph(child.node),
    )
  ) {
    currentRange = {
      from: currentParent.contentFrom,
      to: currentParent.contentFrom + currentParent.node.content.size,
      nodes: currentChildren.map((child) => child.node),
    };
    projectedRange = {
      from: projectedParent.contentFrom,
      to: projectedParent.contentFrom + projectedParent.node.content.size,
      nodes: projectedChildren.map((child) => child.node),
    };
  }
  if (!currentRange) {
    return false;
  }
  const replacement = Fragment.fromArray(projectedRange?.nodes || []);
  const currentFragment = Fragment.fromArray(currentRange.nodes);
  if (!currentFragment.eq(replacement)) {
    const currentNode = currentRange.nodes.length === 1
      ? currentRange.nodes[0]
      : undefined;
    const projectedNode = projectedRange?.nodes.length === 1
      ? projectedRange.nodes[0]
      : undefined;
    const diffStart = currentNode &&
      projectedNode &&
      currentNode.sameMarkup(projectedNode)
      ? currentNode.content.findDiffStart(projectedNode.content)
      : null;
    const diffEnd = diffStart === null
      ? null
      : currentNode!.content.findDiffEnd(projectedNode!.content);

    if (diffStart !== null && diffEnd) {
      let currentDiffTo = diffEnd.a;
      let projectedDiffTo = diffEnd.b;
      if (
        currentDiffTo < diffStart &&
        currentNode!.content.size < projectedNode!.content.size
      ) {
        projectedDiffTo = diffStart + projectedDiffTo - currentDiffTo;
        currentDiffTo = diffStart;
      } else if (projectedDiffTo < diffStart) {
        currentDiffTo = diffStart + currentDiffTo - projectedDiffTo;
        projectedDiffTo = diffStart;
      }
      const contentFrom = currentRange.from + 1;
      transform.replaceWith(
        contentFrom + diffStart,
        contentFrom + currentDiffTo,
        projectedNode!.content.cut(diffStart, projectedDiffTo),
      );
    } else {
      transform.replaceWith(currentRange.from, currentRange.to, replacement);
    }
  }
  return true;
}

function describeProjectionMismatch(
  expected: ProseMirrorNode,
  actual: ProseMirrorNode,
  path = 'doc',
): string {
  if (expected.type !== actual.type) {
    return `${path} type is ${actual.type.name}; expected ${expected.type.name}`;
  }
  if (JSON.stringify(expected.attrs) !== JSON.stringify(actual.attrs)) {
    return `${path} attrs are ${JSON.stringify(actual.attrs)}; expected ${JSON.stringify(expected.attrs)}`;
  }
  if (expected.text !== actual.text) {
    return `${path} text is ${JSON.stringify(actual.text)}; expected ${JSON.stringify(expected.text)}`;
  }
  if (expected.childCount !== actual.childCount) {
    return `${path} has ${actual.childCount} children; expected ${expected.childCount}`;
  }
  for (let index = 0; index < expected.childCount; index += 1) {
    const expectedChild = expected.child(index);
    const actualChild = actual.child(index);
    if (!expectedChild.eq(actualChild)) {
      return describeProjectionMismatch(expectedChild, actualChild, `${path}[${index}]`);
    }
  }
  return `${path} differs in marks or node metadata`;
}

function findNodeSelectionPosition(
  doc: ProseMirrorNode,
  intended: IntendedNodeSelection,
) {
  if (intended.sourceKey) {
    let position: number | undefined;
    doc.descendants((node, offset) => {
      if (position !== undefined) return false;
      if (
        node.type.name === intended.nodeType &&
        node.attrs?.sourceKey === intended.sourceKey
      ) {
        position = offset;
        return false;
      }
      return undefined;
    });
    if (position !== undefined) {
      return position;
    }
  }

  const node = doc.nodeAt(intended.from);
  return node?.type.name === intended.nodeType ? intended.from : undefined;
}

function restoreNodeSelection(
  transaction: Transaction,
  intended: IntendedNodeSelection | undefined,
) {
  if (!intended) {
    return;
  }
  const position = findNodeSelectionPosition(transaction.doc, intended);
  const node = position === undefined ? undefined : transaction.doc.nodeAt(position);
  if (position !== undefined && node && NodeSelection.isSelectable(node)) {
    transaction.setSelection(NodeSelection.create(transaction.doc, position));
  }
}

function captureTextSelectionPoint(
  doc: ProseMirrorNode,
  position: number,
): IntendedTextSelectionPoint {
  const fallbackPosition = Math.max(0, Math.min(position, doc.content.size));
  const resolved = doc.resolve(fallbackPosition);
  const inlineBefore = resolved.nodeBefore;
  const inlineSourceKey = inlineBefore?.attrs?.sourceKey;
  if (
    inlineBefore?.isInline &&
    inlineBefore.content.size > 0 &&
    typeof inlineSourceKey === 'string' &&
    inlineSourceKey
  ) {
    return {
      fallbackPosition,
      offset: inlineBefore.content.size,
      sourceKey: inlineSourceKey,
    };
  }
  for (let depth = resolved.depth; depth > 0; depth -= 1) {
    const sourceKey = resolved.node(depth).attrs?.sourceKey;
    if (typeof sourceKey === 'string' && sourceKey) {
      return {
        fallbackPosition,
        offset: fallbackPosition - resolved.start(depth),
        sourceKey,
      };
    }
  }
  return {
    fallbackPosition,
    offset: 0,
  };
}

function captureTextSelection(
  doc: ProseMirrorNode,
  selection: TextSelection,
): IntendedTextSelection {
  return {
    anchor: captureTextSelectionPoint(doc, selection.anchor),
    head: captureTextSelectionPoint(doc, selection.head),
  };
}

function findTextSelectionPosition(
  doc: ProseMirrorNode,
  intended: IntendedTextSelectionPoint,
) {
  if (intended.sourceKey) {
    let position: number | undefined;
    doc.descendants((node, offset) => {
      if (position !== undefined) return false;
      if (node.attrs?.sourceKey === intended.sourceKey) {
        const contentFrom = offset + 1;
        position = contentFrom + Math.min(intended.offset, node.content.size);
        return false;
      }
      return undefined;
    });
    if (position !== undefined) {
      return position;
    }
  }
  return Math.max(0, Math.min(intended.fallbackPosition, doc.content.size));
}

function restoreTextSelection(
  transaction: Transaction,
  intended: IntendedTextSelection | undefined,
) {
  if (!intended) {
    return;
  }
  const anchor = transaction.doc.resolve(
    findTextSelectionPosition(transaction.doc, intended.anchor),
  );
  const head = transaction.doc.resolve(
    findTextSelectionPosition(transaction.doc, intended.head),
  );
  transaction.setSelection(TextSelection.between(
    anchor,
    head,
    anchor.pos <= head.pos ? 1 : -1,
  ));
}

function findTemporarySourceAttribute(nodes: readonly ProseMirrorNode[]) {
  let suffix = 0;
  let name = 'data-lunar-structural-source-ref';
  const hasAttribute = (attributeName: string) => nodes.some((root) => {
    let found = false;
    root.descendants((node) => {
      if (node.attrs?.htmlAttrs?.[attributeName] !== undefined) {
        found = true;
        return false;
      }
      return undefined;
    });
    return found || root.attrs?.htmlAttrs?.[attributeName] !== undefined;
  });
  while (hasAttribute(name)) {
    suffix += 1;
    name = `data-lunar-structural-source-ref-${suffix}`;
  }
  return name;
}

function addTemporarySourceAttributes(
  node: ProseMirrorNode,
  attributeName: string,
): ProseMirrorNode {
  if (node.isText) {
    return node;
  }
  const content = node.childCount
    ? Fragment.fromArray(Array.from({ length: node.childCount }, (_, index) => (
      addTemporarySourceAttributes(node.child(index), attributeName)
    )))
    : node.content;
  const sourceKey = node.attrs?.sourceKey;
  const attrs = (
    typeof sourceKey === 'string' &&
    sourceKey &&
    !isGeneratedContainerParagraph(node)
  )
    ? {
      ...node.attrs,
      htmlAttrs: {
        ...(node.attrs.htmlAttrs || {}),
        [attributeName]: encodeURIComponent(sourceKey),
      },
    }
    : node.attrs;
  return node.type.create(attrs, content, node.marks);
}

function sameAttributes(
  left: readonly SourceAttribute[],
  right: readonly SourceAttribute[],
) {
  return (
    left.length === right.length &&
    left.every((attribute, index) => {
      const current = right[index];
      return (
        attribute.name === current.name &&
        attribute.value === current.value &&
        attribute.namespace === current.namespace &&
        attribute.prefix === current.prefix
      );
    })
  );
}

function withoutAttributeRanges(attributes: readonly SourceAttribute[]) {
  return attributes.map(({ sourceRange: _sourceRange, ...attribute }) => attribute);
}

function sourceNodesEqual(left: SourceNode | undefined, right: SourceNode) {
  return left === right || JSON.stringify(left) === JSON.stringify(right);
}

function importStructuralChildren(
  sourceDocument: SourceDocument,
  nodes: readonly ProseMirrorNode[],
  parentKey: string,
  canonicalizeSourceUnitKey?: string,
  existingChildKeys: readonly string[] = [],
) {
  const attributeName = findTemporarySourceAttribute(nodes);
  const keyedNodes = nodes.map((node) => addTemporarySourceAttributes(node, attributeName));
  const html = serializeLunarFragment(Fragment.fromArray(keyedNodes), {
    preservePageMarkers: true,
  });
  const imported = parseSourceHtml(html);
  const reserved = new Set<string>();
  const replacements = new Map<string, SourceNode | undefined>();

  const createKey = (kind: string) => createReservedSourceKey(
    sourceDocument,
    kind,
    reserved,
  );

  const convert = (
    importedKey: string,
    nextParentKey: string,
    existingCandidateKey?: string,
    canonicalizeParent = false,
  ): string => {
    const importedNode = getSourceNode(imported, importedKey);
    if (importedNode.kind === 'text') {
      const existingCandidate = existingCandidateKey
        ? sourceDocument.nodes.get(existingCandidateKey)
        : undefined;
      if (
        !canonicalizeParent &&
        existingCandidate?.kind === 'text' &&
        existingCandidate.value === importedNode.value
      ) {
        return existingCandidate.key;
      }
      const key = createKey('text');
      replacements.set(key, {
        key,
        kind: 'text',
        origin: 'inserted',
        originalParentKey: nextParentKey,
        value: importedNode.value,
        originalValue: importedNode.value,
      });
      return key;
    }

    if (importedNode.kind !== 'element') {
      const key = createKey(importedNode.kind);
      replacements.set(key, {
        ...importedNode,
        key,
        origin: 'inserted',
        originalParentKey: nextParentKey,
        sourceRange: undefined,
      });
      return key;
    }

    const sourceKeyAttribute = importedNode.attributes.find(
      (attribute) => attribute.name === attributeName,
    );
    const desiredKey = sourceKeyAttribute
      ? decodeURIComponent(sourceKeyAttribute.value)
      : createKey(importedNode.tagName);
    reserved.add(desiredKey);
    const canonicalizeSubtree = (
      canonicalizeParent ||
      desiredKey === canonicalizeSourceUnitKey
    );
    const cleanAttributes = withoutAttributeRanges(
      importedNode.attributes.filter((attribute) => attribute.name !== attributeName),
    );
    const existing = sourceDocument.nodes.get(desiredKey);
    const reusable = existing?.kind === 'element' && existing.tagName === importedNode.tagName
      ? existing
      : undefined;
    const existingChildKeys = reusable?.childKeys || [];
    const childKeys = importedNode.childKeys.map((childKey, index) => convert(
      childKey,
      desiredKey,
      existingChildKeys[index],
      canonicalizeSubtree,
    ));
    const nextNode: SourceElementNode = !canonicalizeSubtree && reusable && sameAttributes(
      reusable.attributes,
      cleanAttributes,
    )
      ? { ...reusable, childKeys }
      : {
        key: desiredKey,
        kind: 'element',
        origin: 'inserted',
        originalParentKey: nextParentKey,
        tagName: importedNode.tagName,
        namespaceUri: importedNode.namespaceUri,
        attributes: cleanAttributes,
        childKeys,
        originalChildKeys: [...childKeys],
      };
    if (!sourceNodesEqual(sourceDocument.nodes.get(desiredKey), nextNode)) {
      replacements.set(desiredKey, nextNode);
    }
    return desiredKey;
  };

  const root = getSourceParentNode(imported, imported.rootKey);
  return {
    childKeys: root.childKeys.map((key, index) => convert(
      key,
      parentKey,
      existingChildKeys[index],
    )),
    replacements,
  };
}

export function compileSourceStructuralTransaction(
  transaction: Transaction,
  sourceDocument: SourceDocument,
  sourceMap: LunarSourceMap,
  options: StructuralTransactionCompileOptions = {},
): StructuralTransactionCompileResult {
  const affectedSourceKeys = options.canonicalizeSourceUnitKey
    ? new Set([options.canonicalizeSourceUnitKey])
    : new Set(removeUnchangedAffectedAncestors(
      transaction,
      sourceDocument,
      Array.from(new Set(
        collectChangedOldPositions(transaction)
          .map((position) => findClosestSourceBlockKey(transaction.before, position))
          .filter((key): key is string => Boolean(key && sourceDocument.nodes.has(key))),
      )),
    ));
  if (!affectedSourceKeys.size) {
    return {
      kind: 'unsupported',
      transaction,
      code: 'structural-range-not-found',
      message: 'No source-backed block contains the structural transaction.',
    };
  }

  const stableParentKey = findStableParentKey(
    sourceDocument,
    Array.from(affectedSourceKeys),
  );
  if (!stableParentKey) {
    return {
      kind: 'unsupported',
      transaction,
      code: 'structural-parent-not-found',
      message: 'The affected source blocks have no stable common parent.',
    };
  }

  const directAffectedKeys = new Set(
    Array.from(affectedSourceKeys)
      .map((key) => findDirectChildUnderParent(sourceDocument, stableParentKey, key))
      .filter((key): key is string => Boolean(key)),
  );
  const oldRanges = Array.from(directAffectedKeys)
    .map((key) => findLunarSourceElementRange(sourceMap, key))
    .filter((range): range is NonNullable<typeof range> => Boolean(range));
  if (!oldRanges.length) {
    return {
      kind: 'unsupported',
      transaction,
      code: 'structural-range-not-found',
      message: 'The stable source children have no ProseMirror ranges.',
    };
  }

  const oldFrom = Math.min(...oldRanges.map((range) => range.pmFrom));
  const oldTo = Math.max(...oldRanges.map((range) => range.pmTo));
  const newFrom = transaction.mapping.map(oldFrom, -1);
  const newTo = transaction.mapping.map(oldTo, 1);
  const identityTransform = planStructuralSourceKeys(
    transaction.doc,
    sourceDocument,
    newFrom,
    newTo,
  );
  const intendedNodeSelection = transaction.selection instanceof NodeSelection
    ? {
      from: transaction.selection.from,
      nodeType: transaction.selection.node.type.name,
      sourceKey: identityTransform.doc.nodeAt(transaction.selection.from)?.attrs?.sourceKey || undefined,
    }
    : undefined;
  const originalTextSelection = transaction.selection instanceof TextSelection
    ? transaction.selection
    : undefined;
  const normalizedDoc = identityTransform.doc;
  const projectedParent = findProjectedParent(
    normalizedDoc,
    sourceDocument,
    stableParentKey,
  );
  if (!projectedParent) {
    return {
      kind: 'unsupported',
      transaction,
      code: 'structural-parent-not-found',
      message: `Stable source parent ${stableParentKey} is not present after the transaction.`,
    };
  }

  const projectedParentChildren = collectDirectChildPositions(
    projectedParent.node,
    projectedParent.contentFrom,
  );
  const projectedDirectSourceKeys = new Set(
    projectedParentChildren
      .map((child) => child.node.attrs?.sourceKey)
      .filter((key): key is string => typeof key === 'string' && Boolean(key)),
  );
  const rebuildGeneratedContainerParent = (
    projectedParentChildren.some((child) => isGeneratedContainerParagraph(child.node)) &&
    Array.from(directAffectedKeys).some((key) => !projectedDirectSourceKeys.has(key))
  );
  const replacementChildren = rebuildGeneratedContainerParent
    ? projectedParentChildren.map((child) => child.node)
    : selectReplacementChildren(
      projectedParentChildren,
      newFrom,
      newTo,
      directAffectedKeys,
    );
  const sourceParent = getSourceParentNode(sourceDocument, stableParentKey);
  const imported = importStructuralChildren(
    sourceDocument,
    replacementChildren,
    stableParentKey,
    options.canonicalizeSourceUnitKey,
    rebuildGeneratedContainerParent ? sourceParent.childKeys : [],
  );
  const affectedIndexes = rebuildGeneratedContainerParent
    ? sourceParent.childKeys.map((_key, index) => index)
    : Array.from(directAffectedKeys)
      .map((key) => sourceParent.childKeys.indexOf(key))
      .filter((index) => index >= 0);
  if (!affectedIndexes.length) {
    return {
      kind: 'unsupported',
      transaction,
      code: 'structural-range-not-found',
      message: 'The affected source children are no longer attached to their stable parent.',
    };
  }
  const firstIndex = Math.min(...affectedIndexes);
  const lastIndex = Math.max(...affectedIndexes);
  const nextParent = {
    ...sourceParent,
    childKeys: [
      ...sourceParent.childKeys.slice(0, firstIndex),
      ...imported.childKeys,
      ...sourceParent.childKeys.slice(lastIndex + 1),
    ],
  };
  imported.replacements.set(stableParentKey, nextParent);
  const previousSubtreeKeys = collectSourceSubtreeKeys(
    sourceDocument,
    directAffectedKeys,
  );
  if (options.canonicalizeSourceUnitKey) {
    const stagedNodes = createSourceNodeMapOverlay(
      sourceDocument.nodes,
      imported.replacements,
    );
    const nextSubtreeKeys = collectSourceSubtreeKeys(
      { ...sourceDocument, nodes: stagedNodes },
      imported.childKeys,
    );
    previousSubtreeKeys.forEach((key) => {
      if (!nextSubtreeKeys.has(key)) {
        imported.replacements.set(key, undefined);
      }
    });
  }
  const replaceNodes = createReplaceNodesMutation(
    sourceDocument,
    Array.from(imported.replacements, ([key, value]) => ({ key, value })),
  );
  const forward = createSourceMutationBatch([replaceNodes], options.operationId);
  const applied = applySourceMutationBatch(sourceDocument, forward);
  const nextSubtreeKeys = collectSourceSubtreeKeys(
    applied.document,
    imported.childKeys,
  );
  const projectionDocument = createStructuralProjectionDocument(
    applied.document,
    stableParentKey,
    imported.childKeys,
    // A canonicalized SourceUnit is self-contained. Preserve the parent tag
    // (list/table parsing context), but don't reparse all its untouched siblings.
    Boolean(options.canonicalizeSourceUnitKey) && !rebuildGeneratedContainerParent,
  );
  const projection = projectLunarSourceDocument(projectionDocument);
  let placement = getStableParentProjectionPlacement(
    identityTransform.doc,
    projection.doc,
    applied.document,
    stableParentKey,
    directAffectedKeys,
    new Set(imported.childKeys),
  );
  if (!placement.matches) {
    reconcileStableParentProjection(
      identityTransform,
      projection.doc,
      applied.document,
      stableParentKey,
      directAffectedKeys,
      new Set(imported.childKeys),
    );
    placement = getStableParentProjectionPlacement(
      identityTransform.doc,
      projection.doc,
      applied.document,
      stableParentKey,
      directAffectedKeys,
      new Set(imported.childKeys),
    );
  }
  if (!placement.matches) {
    return {
      kind: 'unsupported',
      transaction,
      code: 'structural-projection-mismatch',
      message: 'The reconstructed source subtree does not match the affected ProseMirror range.',
    };
  }

  const mappedTextSelection = originalTextSelection?.map(
    identityTransform.doc,
    identityTransform.mapping,
  );
  const intendedTextSelection = mappedTextSelection instanceof TextSelection
    ? captureTextSelection(identityTransform.doc, mappedTextSelection)
    : undefined;
  identityTransform.steps.forEach((step) => transaction.step(step));
  const nextSourceMap = replaceLunarSourceMapSubtree(
    sourceMap,
    transaction.mapping,
    transaction.doc,
    applied.document,
    projection.sourceMap,
    previousSubtreeKeys,
    nextSubtreeKeys,
    placement.positionOffset,
    { deferUnchangedMapping: Boolean(options.canonicalizeSourceUnitKey) },
  );
  transaction.step(new SourceMutationStep(
    forward,
    applied.inverse,
    nextSourceMap,
    sourceMap,
  ));
  restoreNodeSelection(transaction, intendedNodeSelection);
  restoreTextSelection(transaction, intendedTextSelection);
  return {
    kind: 'compiled',
    transaction,
    operationId: forward.operationId,
  };
}
