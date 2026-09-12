import {
  DOMSerializer,
  type Fragment,
  type Node as ProseMirrorNode,
} from 'prosemirror-model';
import { stripEditorArtifacts } from '@/utils/html-handler';
import { getCleanReviewDomHtml } from '@/utils/review-dom';
import { unwrapGeneratedContainerParagraphs } from './generated-container';
import { lunarSchema } from './node-specs';

export function serializeLunarHtml(doc: ProseMirrorNode): string {
  return serializeLunarFragment(doc.content);
}

function protectNonBreakingSpaces(container: HTMLElement) {
  if (!container.textContent?.includes('\u00a0')) {
    return undefined;
  }
  let token = '\ue000lunar-nbsp\ue001';
  const currentHtml = container.innerHTML;
  while (currentHtml.includes(token)) {
    token += 'x';
  }

  const pending = Array.from(container.childNodes);
  while (pending.length) {
    const node = pending.pop()!;
    if (node.nodeType === Node.TEXT_NODE) {
      node.nodeValue = (node.nodeValue || '').replace(/\u00a0/g, token);
    } else {
      pending.push(...Array.from(node.childNodes));
    }
  }
  return token;
}

export function serializeLunarFragment(
  fragment: Fragment,
  options: { preservePageMarkers?: boolean } = {},
): string {
  const container = document.createElement('div');
  DOMSerializer.fromSchema(lunarSchema).serializeFragment(fragment, { document }, container);
  const nonBreakingSpaceToken = protectNonBreakingSpaces(container);
  const serialized = unwrapGeneratedContainerParagraphs(
    stripEditorArtifacts(getCleanReviewDomHtml(container), options),
  );
  return nonBreakingSpaceToken
    ? serialized.split(nonBreakingSpaceToken).join('\u00a0')
    : serialized;
}
