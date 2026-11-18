import type {
  Node as ProseMirrorNode,
  Transaction,
} from '@mache-hangar/lunar-editor-core/pm';
import type { AiCompiledTextChange } from './proposal-compiler';

/** Read-only, JSON-safe navigation data. Never used to apply an edit. */
export type AiEditNodeReference = {
  version: 1;
  nodeType: string;
  path: number[];
  label: string;
  textHash: string;
  beforeHash: string;
  afterHash: string;
  documentHash: string;
  occurrenceCount: number;
};

// Compact content fingerprints, not security/authentication hashes. Formatting
// and transient source offsets deliberately do not participate in the identity.
function fingerprint(value: string) {
  let first = 2166136261;
  let second = 5381;
  for (let index = 0; index < value.length; index++) {
    const code = value.charCodeAt(index);
    first = Math.imul(first ^ code, 16777619);
    second = Math.imul(second, 33) ^ code;
  }
  return (
    (first >>> 0).toString(16).padStart(8, '0') +
    (second >>> 0).toString(16).padStart(8, '0')
  );
}

function nodeText(node: ProseMirrorNode): string {
  if (node.isText) return node.text || '';
  if (typeof node.attrs.latex === 'string') return node.attrs.latex;
  const parts: string[] = [];
  node.forEach((child) => parts.push(nodeText(child)));
  return parts.join('');
}

function collectNodes(doc: ProseMirrorNode) {
  const nodes: Array<{
    node: ProseMirrorNode;
    from: number;
    to: number;
    path: number[];
    text: string;
    hash: string;
  }> = [];
  const visit = (parent: ProseMirrorNode, start: number, path: number[]) => {
    parent.forEach((node, offset, index) => {
      const from = start + offset;
      const nextPath = [...path, index];
      if (node.isTextblock || (node.isBlock && node.isAtom)) {
        const text = nodeText(node).replace(/\s+/g, ' ').trim();
        nodes.push({
          node,
          from,
          to: from + node.nodeSize,
          path: nextPath,
          text,
          hash: fingerprint(`${node.type.name}:${text}`),
        });
      } else if (node.childCount) {
        visit(node, from + 1, nextPath);
      }
    });
  };
  visit(doc, 0, []);
  return nodes;
}

export function createAiEditNodeReferences(
  transaction: Transaction,
  changes: readonly AiCompiledTextChange[]
): AiEditNodeReference[] {
  const nodes = collectNodes(transaction.doc);
  const documentHash = fingerprint(nodes.map((node) => node.hash).join(':'));
  const ranges = changes.flatMap((change) => [
    { from: transaction.mapping.map(change.pmFrom, -1), to: transaction.mapping.map(change.pmTo, 1) },
    ...(change.destinationPosition === undefined ? [] : [{
      from: transaction.mapping.map(change.destinationPosition, -1),
      to: transaction.mapping.map(change.destinationPosition, 1),
    }]),
  ]);
  return nodes
    .flatMap((item, index): AiEditNodeReference[] => {
      // A completely removed block has no node to navigate to. An empty text
      // replacement within a surviving paragraph still points at that paragraph.
      const affected = ranges.some(({ from, to }) =>
        from === to
          ? item.from < from && item.to > to
          : item.from < to && item.to > from
      );
      if (!affected || item.path.length > 64) return [];
      return [
        {
          version: 1,
          nodeType: item.node.type.name,
          path: item.path,
          label: item.text.slice(0, 96) || '空段落',
          textHash: item.hash,
          beforeHash: nodes[index - 1]?.hash || '',
          afterHash: nodes[index + 1]?.hash || '',
          documentHash,
          occurrenceCount: nodes.filter((node) => node.hash === item.hash)
            .length,
        },
      ];
    })
    .slice(0, 100);
}

export function findAiEditNodePosition(
  doc: ProseMirrorNode,
  reference: AiEditNodeReference
) {
  if (reference.version !== 1) return undefined;
  const nodes = collectNodes(doc);
  const matches = nodes.filter(
    (item) =>
      item.node.type.name === reference.nodeType &&
      item.hash === reference.textHash
  );
  if (matches.length === 1 && reference.occurrenceCount === 1)
    return matches[0].from;
  if (!matches.length) return undefined;
  const contextual = matches.filter((item) => {
    const index = nodes.indexOf(item);
    return (
      (nodes[index - 1]?.hash || '') === reference.beforeHash &&
      (nodes[index + 1]?.hash || '') === reference.afterHash
    );
  });
  if (contextual.length === 1) return contextual[0].from;
  // A path alone is unsafe after insertions/deletions. Only use it to resolve
  // duplicates when the complete ordered document content still matches.
  if (
    fingerprint(nodes.map((node) => node.hash).join(':')) !==
    reference.documentHash
  )
    return undefined;
  return matches.find(
    (item) =>
      item.path.length === reference.path.length &&
      item.path.every((value, index) => value === reference.path[index])
  )?.from;
}
