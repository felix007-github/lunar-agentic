import {
  type Fragment,
  type Node as ProseMirrorNode,
  type Transaction,
  Mapping,
  Transform,
} from '@mache-hangar/lunar-editor-core/pm';
import { projectLunarSourceDocument } from '../schema/index';
import {
  createSourceNodeMapOverlay,
  findSourceParentKey,
  getSourceParentNode,
  type SourceDocument,
} from '@mache-hangar/lunar-editor-core/source/model';
import type { LunarReviewSourceTarget } from './review-compiler';
import {
  collectSourceSubtreeKeys,
  createSourceSubtreeProjectionDocument,
} from '@mache-hangar/lunar-editor-core/source/scoped-projection';
import {
  findLunarSourceElementRange,
  replaceLunarSourceMapSubtree,
  type LunarSourceMap,
} from '@mache-hangar/lunar-editor-core/source/source-map';

type ReviewScope = {
  from: number;
  to: number;
  parentKey: string;
  roots: readonly string[];
};

type ProjectedReviewScope = ReviewScope & {
  content: Fragment;
  projection: LunarSourceMap;
  projectionFrom: number;
  previousKeys: ReadonlySet<string>;
  nextKeys: ReadonlySet<string>;
};

function sourceBlockScope(
  doc: ProseMirrorNode,
  map: LunarSourceMap,
  targetKey: string
) {
  const range = findLunarSourceElementRange(map, targetKey);
  if (
    !range ||
    range.pmFrom < 0 ||
    range.pmTo > doc.content.size ||
    range.pmTo <= range.pmFrom
  )
    return undefined;
  const target = doc.nodeAt(range.pmFrom);
  if (
    target?.attrs?.sourceKey !== targetKey ||
    target.nodeSize !== range.pmTo - range.pmFrom
  )
    return undefined;
  if (target.isBlock)
    return { key: targetKey, from: range.pmFrom, to: range.pmTo };
  const resolved = doc.resolve(range.pmFrom);
  for (let depth = resolved.depth; depth > 0; depth--) {
    const node = resolved.node(depth);
    const key = node.attrs?.sourceKey;
    if (node.isBlock && typeof key === 'string' && key) {
      return { key, from: resolved.before(depth), to: resolved.after(depth) };
    }
  }
  return undefined;
}

function collectReviewScopes(
  before: ProseMirrorNode,
  document: SourceDocument,
  map: LunarSourceMap,
  targets: readonly LunarReviewSourceTarget[]
) {
  const scopes: ReviewScope[] = [];
  for (const target of targets) {
    const block = sourceBlockScope(before, map, target.sourceKey);
    if (!block) return undefined;
    const parentKey = findSourceParentKey(document, block.key);
    if (!parentKey) return undefined;
    const parent = before.resolve(block.from).parent;
    if (
      parentKey === document.rootKey
        ? parent !== before
        : parent.attrs?.sourceKey !== parentKey
    ) {
      return undefined;
    }
    scopes.push({ ...block, parentKey, roots: [block.key] });
  }
  return mergeReviewScopes(scopes, document);
}

function mergeReviewScopes(scopes: ReviewScope[], document: SourceDocument) {
  scopes.sort((left, right) => left.from - right.from || right.to - left.to);
  const merged: ReviewScope[] = [];
  for (const scope of scopes) {
    const previous = merged[merged.length - 1];
    if (previous && previous.from <= scope.from && scope.to <= previous.to)
      continue;
    if (
      previous &&
      previous.to === scope.from &&
      previous.parentKey === scope.parentKey
    ) {
      const parent = getSourceParentNode(document, scope.parentKey);
      const first = parent.childKeys.indexOf(previous.roots[0]);
      const last = parent.childKeys.indexOf(
        scope.roots[scope.roots.length - 1]
      );
      if (first < 0 || last < first) return undefined;
      previous.roots = parent.childKeys.slice(first, last + 1);
      previous.to = scope.to;
    } else {
      if (previous && scope.from < previous.to) return undefined;
      merged.push(scope);
    }
  }
  return merged;
}

function widenReviewScope(
  before: ProseMirrorNode,
  document: SourceDocument,
  map: LunarSourceMap,
  scope: ReviewScope
) {
  const block = sourceBlockScope(before, map, scope.parentKey);
  if (!block) return undefined;
  const parentKey = findSourceParentKey(document, block.key);
  if (!parentKey) return undefined;
  const parent = before.resolve(block.from).parent;
  if (
    parentKey === document.rootKey
      ? parent !== before
      : parent.attrs?.sourceKey !== parentKey
  )
    return undefined;
  return { from: block.from, to: block.to, parentKey, roots: [block.key] };
}

function expandReviewRoots(
  document: SourceDocument,
  roots: readonly string[],
  targets: ReadonlyMap<string, LunarReviewSourceTarget['mode']>
): string[] {
  return roots.flatMap((key) => {
    const mode = targets.get(key);
    if (mode === 'remove') return [];
    return mode === 'unwrap'
      ? expandReviewRoots(
          document,
          getSourceParentNode(document, key).childKeys,
          targets
        )
      : [key];
  });
}

function hasStableBoundaries(before: ProseMirrorNode, scope: ReviewScope) {
  // Removing a block between generated inline runs can merge those runs. That
  // needs the complete parent context, rather than an isolated block window.
  const neighbors = [
    before.resolve(scope.from).nodeBefore,
    before.resolve(scope.to).nodeAfter,
  ];
  return neighbors.every(
    (node) => !node || (node.isBlock && Boolean(node.attrs?.sourceKey))
  );
}

function contextMatches(
  before: ProseMirrorNode,
  previousMap: LunarSourceMap,
  projectedDoc: ProseMirrorNode,
  projectedMap: LunarSourceMap,
  nextKeys: ReadonlySet<string>
) {
  // Pruned ancestors must keep their node type and attributes. In particular,
  // an add/del ancestor must not silently change between inline and block mode.
  return projectedMap.elements.every((range) => {
    if (nextKeys.has(range.sourceKey)) return true;
    const oldRange = findLunarSourceElementRange(previousMap, range.sourceKey);
    const oldNode =
      oldRange && oldRange.pmFrom >= 0 && oldRange.pmTo <= before.content.size
        ? before.nodeAt(oldRange.pmFrom)
        : undefined;
    const newNode = projectedDoc.nodeAt(range.pmFrom);
    return Boolean(oldNode && newNode && oldNode.sameMarkup(newNode));
  });
}

function projectReviewScope(
  before: ProseMirrorNode,
  previous: SourceDocument,
  document: SourceDocument,
  map: LunarSourceMap,
  scope: ReviewScope,
  targets: ReadonlyMap<string, LunarReviewSourceTarget['mode']>
): ProjectedReviewScope | undefined {
  if (!hasStableBoundaries(before, scope)) return undefined;
  const roots = expandReviewRoots(previous, scope.roots, targets);
  if (
    roots.some((key) => findSourceParentKey(document, key) !== scope.parentKey)
  )
    return undefined;
  const context = createSourceSubtreeProjectionDocument(
    document,
    scope.parentKey
  );
  if (!context) return undefined;
  const parent = getSourceParentNode(document, scope.parentKey);
  const scopedDocument = {
    ...context,
    nodes: createSourceNodeMapOverlay(
      context.nodes,
      new Map([[parent.key, { ...parent, childKeys: roots }]])
    ),
  };
  const projection = projectLunarSourceDocument(
    scopedDocument,
    before.type.schema
  );
  const parentRange =
    scope.parentKey === document.rootKey
      ? undefined
      : findLunarSourceElementRange(projection.sourceMap, scope.parentKey);
  const parentNode =
    scope.parentKey === document.rootKey
      ? projection.doc
      : parentRange && projection.doc.nodeAt(parentRange.pmFrom);
  if (!parentNode) return undefined;
  const rootKeys = new Set(roots);
  let keyedBlocks = true;
  parentNode.forEach((node) => {
    if (!node.isBlock || !rootKeys.has(node.attrs?.sourceKey))
      keyedBlocks = false;
  });
  if (!keyedBlocks) return undefined;
  const nextKeys = collectSourceSubtreeKeys(document, roots);
  if (
    !contextMatches(before, map, projection.doc, projection.sourceMap, nextKeys)
  )
    return undefined;
  return {
    ...scope,
    content: parentNode.content,
    projection: projection.sourceMap,
    projectionFrom: parentRange ? parentRange.pmFrom + 1 : 0,
    previousKeys: collectSourceSubtreeKeys(previous, scope.roots),
    nextKeys,
  };
}

/** Validate local source projections against a complete PM document assembled
 * from the unchanged input plus scoped replacements. No input transaction is
 * modified until all scopes, including the content outside them, are valid. */
export function projectReviewTransaction(
  transaction: Transaction,
  previous: SourceDocument,
  document: SourceDocument,
  sourceMap: LunarSourceMap,
  targets: readonly LunarReviewSourceTarget[]
) {
  let scopes = collectReviewScopes(
    transaction.before,
    previous,
    sourceMap,
    targets
  );
  if (!scopes?.length) return undefined;
  const targetModes = new Map(
    targets.map((target) => [target.sourceKey, target.mode])
  );
  const projected: ProjectedReviewScope[] = [];
  const widened = new Set<string>();
  for (let index = 0; index < scopes.length; index++) {
    const scope = scopes[index];
    const result = projectReviewScope(
      transaction.before,
      previous,
      document,
      sourceMap,
      scope,
      targetModes
    );
    if (!result) {
      // Generated paragraphs may join after a block is removed. Retry with the
      // nearest source-backed parent, without projecting its unrelated peers.
      const parent = widenReviewScope(
        transaction.before,
        previous,
        sourceMap,
        scope
      );
      if (!parent || widened.has(parent.roots[0])) return undefined;
      widened.add(parent.roots[0]);
      scopes = mergeReviewScopes(
        scopes.map((candidate) => (candidate === scope ? parent : candidate)),
        previous
      );
      if (!scopes?.length) return undefined;
      projected.length = 0;
      index = -1;
      continue;
    }
    projected.push(result);
  }
  const expected = new Transform(transaction.before);
  const reconciliation = new Transform(transaction.doc);
  for (const scope of [...projected].reverse()) {
    expected.replaceWith(scope.from, scope.to, scope.content);
    const from = transaction.mapping.map(scope.from, -1);
    const to = transaction.mapping.map(scope.to, 1);
    if (!reconciliation.doc.slice(from, to).content.eq(scope.content)) {
      reconciliation.replaceWith(from, to, scope.content);
    }
  }
  if (!expected.doc.eq(reconciliation.doc)) return undefined;
  const mapping = new Mapping([...transaction.mapping.maps]);
  mapping.appendMapping(reconciliation.mapping);
  let nextMap = sourceMap;
  projected.forEach((scope, index) => {
    const from = mapping.map(scope.from, -1);
    nextMap = replaceLunarSourceMapSubtree(
      nextMap,
      index === 0 ? mapping : new Mapping(),
      reconciliation.doc,
      document,
      scope.projection,
      scope.previousKeys,
      scope.nextKeys,
      from - scope.projectionFrom,
      { deferUnchangedMapping: true }
    );
  });
  return { reconciliation, sourceMap: nextMap };
}
