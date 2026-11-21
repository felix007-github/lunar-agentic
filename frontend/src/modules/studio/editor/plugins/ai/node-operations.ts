import type { EditorState } from '@mache-hangar/lunar-editor-core/pm';
import { findSourceParentKey } from '@mache-hangar/lunar-editor-core/source/model';
import { getLunarSourceState } from '@mache-hangar/lunar-editor-core/source/source-map-plugin';

export const AI_NODE_ACTIONS = [
  'delete',
  'insert_before',
  'insert_after',
  'replace',
  'move_before',
  'move_after',
] as const;
export type AiNodeAction = (typeof AI_NODE_ACTIONS)[number];
export type AiNodeAnchor = {
  sourceKey: string;
  parentSourceKey: string;
  expectedTagName: string;
};
export type AiNodeCandidate = {
  candidateId: string;
  order: number;
  tagName: string;
  text: string;
  selected: boolean;
  parentId?: string;
  target: AiNodeAnchor;
};
export const AI_CONTENT_TAGS = [
  'p',
  'h1',
  'h2',
  'h3',
  'h4',
  'h5',
  'h6',
  'blockquote',
  'ul',
  'ol',
  'li',
  'table',
  'thead',
  'tbody',
  'tfoot',
  'tr',
  'td',
  'th',
] as const;
export type AiNodeContent = {
  tagName: (typeof AI_CONTENT_TAGS)[number];
  text?: string;
  children?: readonly AiNodeContent[];
};
export type AiEditNodeOperation = {
  operationId: string;
  type: 'edit_node';
  action: AiNodeAction;
  target: AiNodeAnchor;
  destination?: AiNodeAnchor;
  content?: readonly AiNodeContent[];
};

export function parseNodeOperation(
  value: Record<string, unknown>
): AiEditNodeOperation {
  if (!AI_NODE_ACTIONS.includes(value.action as AiNodeAction))
    throw new Error('Unsupported node action.');
  const action = value.action as AiNodeAction;
  const content = action === 'replace' || action.startsWith('insert_');
  const move = action.startsWith('move_');
  const fields = [
    'operationId',
    'type',
    'action',
    'target',
    ...(content ? ['content'] : []),
    ...(move ? ['destination'] : []),
  ];
  const exactFields = (item: Record<string, unknown>, names: string[]) => {
    if (
      Object.keys(item).length !== names.length ||
      names.some((k) => !(k in item))
    )
      throw new Error('Invalid node operation fields.');
  };
  exactFields(value, fields);
  if (
    typeof value.operationId !== 'string' ||
    !value.operationId ||
    value.type !== 'edit_node'
  )
    throw new Error('Invalid node operation identity.');
  const anchor = (raw: unknown): AiNodeAnchor => {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw))
      throw new Error('Invalid node anchor.');
    const item = raw as Record<string, unknown>;
    exactFields(item, ['sourceKey', 'parentSourceKey', 'expectedTagName']);
    if (
      Object.values(item).some(
        (v) => typeof v !== 'string' || !v || v.length > 256
      )
    )
      throw new Error('Invalid node anchor fields.');
    return item as AiNodeAnchor;
  };
  if (content) validateNodeContent(value.content);
  return {
    operationId: value.operationId,
    type: 'edit_node',
    action,
    target: anchor(value.target),
    ...(move ? { destination: anchor(value.destination) } : {}),
    ...(content ? { content: value.content as readonly AiNodeContent[] } : {}),
  };
}

const childTags: Record<string, readonly string[]> = {
  blockquote: [
    'p',
    'h1',
    'h2',
    'h3',
    'h4',
    'h5',
    'h6',
    'ul',
    'ol',
    'blockquote',
  ],
  ul: ['li'],
  ol: ['li'],
  li: ['p', 'ul', 'ol', 'blockquote'],
  table: ['thead', 'tbody', 'tfoot', 'tr'],
  thead: ['tr'],
  tbody: ['tr'],
  tfoot: ['tr'],
  tr: ['td', 'th'],
  td: ['p', 'ul', 'ol', 'blockquote'],
  th: ['p', 'ul', 'ol', 'blockquote'],
};
const rootTags = new Set([
  'p',
  'h1',
  'h2',
  'h3',
  'h4',
  'h5',
  'h6',
  'blockquote',
  'ul',
  'ol',
  'table',
]);

/** Typed content only: no model HTML, attributes, executable strings or source coordinates. */
export function validateNodeContent(
  value: unknown
): asserts value is readonly AiNodeContent[] {
  let nodes = 0;
  let characters = 0;
  const visit = (node: unknown, depth: number) => {
    if (!node || typeof node !== 'object' || Array.isArray(node))
      throw new Error('Invalid content node.');
    const item = node as Record<string, unknown>;
    if (
      ++nodes > 256 ||
      depth > 6 ||
      Object.keys(item).some(
        (k) => !['tagName', 'text', 'children'].includes(k)
      )
    ) {
      throw new Error(
        'Content structure exceeds its limits or contains unsupported fields.'
      );
    }
    if (!AI_CONTENT_TAGS.includes(item.tagName as AiNodeContent['tagName']))
      throw new Error('Unsupported content tag.');
    const allowed = childTags[item.tagName as string];
    if (allowed) {
      if (
        'text' in item ||
        !Array.isArray(item.children) ||
        !item.children.length
      )
        throw new Error('Container requires child nodes.');
      for (const child of item.children) {
        if (!allowed.includes(child?.tagName))
          throw new Error('Invalid content parent/child relationship.');
        visit(child, depth + 1);
      }
      if (item.tagName === 'table') {
        const rows = (item.children as AiNodeContent[]).flatMap((n) =>
          n.tagName === 'tr' ? [n] : [...n.children!]
        );
        if (
          rows.some((row) => row.children!.length !== rows[0].children!.length)
        )
          throw new Error('Generated tables require a rectangular cell grid.');
      }
    } else {
      if (
        'children' in item ||
        typeof item.text !== 'string' ||
        item.text.includes('\0')
      )
        throw new Error('Text block requires plain text.');
      characters += item.text.length;
      if (characters > 20000)
        throw new Error('Content text exceeds its budget.');
    }
  };
  if (!Array.isArray(value) || !value.length || value.length > 20)
    throw new Error('Expected 1-20 content blocks.');
  value.forEach((node) => {
    if (!rootTags.has(node?.tagName)) throw new Error('Invalid content root.');
    visit(node, 1);
  });
}

export function nodeContentHtml(content: readonly AiNodeContent[]): string {
  validateNodeContent(content);
  const escape = (text: string) =>
    text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const render = (node: AiNodeContent): string =>
    `<${node.tagName}>${node.children ? node.children.map(render).join('') : escape(node.text!)}</${node.tagName}>`;
  return content.map(render).join('');
}

/** A bounded ordered window around the live selection, independent of prose retrieval. */
export function createNodeCatalog(state: EditorState, maxCharacters: number) {
  const source = getLunarSourceState(state)!;
  const drafts: Array<AiNodeCandidate & { from: number; to: number }> = [];
  state.doc.descendants((node, from) => {
    const key = node.attrs.sourceKey;
    const original =
      typeof key === 'string' ? source.document.nodes.get(key) : undefined;
    if (
      node.isBlock &&
      original?.kind === 'element' &&
      !['html', 'body'].includes(original.tagName)
    ) {
      const parent = findSourceParentKey(source.document, key);
      if (parent)
        drafts.push({
          candidateId: `node-${drafts.length + 1}`,
          order: drafts.length + 1,
          tagName: original.tagName,
          text: node.textContent.replace(/\s+/g, ' ').slice(0, 160),
          selected: false,
          target: {
            sourceKey: key,
            parentSourceKey: parent,
            expectedTagName: original.tagName,
          },
          from,
          to: from + node.nodeSize,
        });
    }
    // Whole tables are supported; row/cell topology needs the table extension's own commands.
    return original?.kind !== 'element' || original.tagName !== 'table';
  });
  const selected = drafts
    .filter((n) => n.from <= state.selection.from && n.to >= state.selection.to)
    .sort((a, b) => a.to - a.from - (b.to - b.from))[0];
  const center = Math.max(
    0,
    selected
      ? drafts.indexOf(selected)
      : drafts.findIndex((n) => n.from >= state.selection.from)
  );
  const start = Math.max(0, center - 32);
  const window = drafts.slice(start, start + 128);
  const byKey = new Map(window.map((n) => [n.target.sourceKey, n.candidateId]));
  let used = 0;
  const nodes = [];
  for (const node of window) {
    if (used + node.text.length > maxCharacters) break;
    used += node.text.length;
    const { candidateId, order, tagName, text, target } = node;
    const candidate = { candidateId, order, tagName, text, target };
    const parentId = byKey.get(node.target.parentSourceKey);
    nodes.push({
      ...candidate,
      selected: node === selected,
      ...(parentId ? { parentId } : {}),
    });
  }
  const included = new Set(nodes.map((n) => n.candidateId));
  return {
    nodes: nodes.map((n) =>
      n.parentId && !included.has(n.parentId)
        ? { ...n, parentId: undefined }
        : n
    ),
    truncated: start > 0 || nodes.length < drafts.length,
    usedCharacters: used,
  };
}
