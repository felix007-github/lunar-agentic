import {
  Fragment,
  type Node as ProseMirrorNode,
} from '@mache-hangar/lunar-editor-core/pm';

/** New generated content receives identities from the source compiler on import. */
export function clearSourceKeys(node: ProseMirrorNode): ProseMirrorNode {
  if (node.isText) return node;
  const children: ProseMirrorNode[] = [];
  node.forEach((child) => children.push(clearSourceKeys(child)));
  const attrs = Object.prototype.hasOwnProperty.call(node.attrs, 'sourceKey')
    ? { ...node.attrs, sourceKey: null }
    : node.attrs;
  return node.type.create(attrs, Fragment.fromArray(children), node.marks);
}
