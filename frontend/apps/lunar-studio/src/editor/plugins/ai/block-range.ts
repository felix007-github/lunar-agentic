import type { EditorState } from '@mache-hangar/lunar-editor-core/pm';
import {
  isSourceParentNode,
  type SourceDocument,
} from '@mache-hangar/lunar-editor-core/source/model';
import {
  findLunarSourceElementRange,
  type LunarSourceMap,
} from '@mache-hangar/lunar-editor-core/source/source-map';

const aiMergeableBlockNodeTypeByTag = new Map([
  ['p', 'paragraph'],
  ['para', 'paragraph'],
  ['h1', 'heading_1'],
  ['h2', 'heading_2'],
  ['h3', 'heading_3'],
  ['h4', 'heading_4'],
  ['h5', 'heading_5'],
  ['h6', 'heading_6'],
  ['li', 'list_item'],
]);

/**
 * Returns the exact SourceUnit sequence for an AI replacement that may safely
 * collapse sibling text blocks into the first block. Source-only formatting
 * nodes are ignored; visible text or structural elements are not.
 */
export function collectAiSiblingBlockRangeUnitKeys(
  state: EditorState,
  document: SourceDocument,
  sourceMap: LunarSourceMap,
  parentKey: string,
  startUnitKey: string,
  endUnitKey: string,
  maxUnitCount = Number.POSITIVE_INFINITY
) {
  const parent = document.nodes.get(parentKey);
  if (!parent || !isSourceParentNode(parent)) {
    return undefined;
  }
  const startIndex = parent.childKeys.indexOf(startUnitKey);
  const endIndex = parent.childKeys.indexOf(endUnitKey);
  if (startIndex < 0 || endIndex <= startIndex) {
    return undefined;
  }

  const sourceUnitKeys: string[] = [];
  for (const childKey of parent.childKeys.slice(startIndex, endIndex + 1)) {
    const child = document.nodes.get(childKey);
    if (!child) {
      return undefined;
    }
    if (child.kind !== 'element') {
      if (child.kind === 'text' && child.value.trim()) {
        return undefined;
      }
      // Formatting whitespace, comments, and doctypes do not have a visible
      // ProseMirror block and therefore are not protocol SourceUnits.
      continue;
    }

    const expectedNodeType = aiMergeableBlockNodeTypeByTag.get(
      child.tagName.toLowerCase()
    );
    const range = findLunarSourceElementRange(sourceMap, child.key);
    if (
      !expectedNodeType ||
      !range ||
      range.nodeType !== expectedNodeType ||
      !state.schema.nodes[range.nodeType]?.isBlock
    ) {
      return undefined;
    }
    sourceUnitKeys.push(child.key);
  }

  return sourceUnitKeys.length >= 2 &&
    sourceUnitKeys[0] === startUnitKey &&
    sourceUnitKeys.at(-1) === endUnitKey &&
    sourceUnitKeys.length <= maxUnitCount
    ? sourceUnitKeys
    : undefined;
}
