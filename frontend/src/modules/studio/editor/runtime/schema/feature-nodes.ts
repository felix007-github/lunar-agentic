import { type DOMOutputSpec, type NodeSpec } from '@mache-hangar/lunar-editor-core/pm';
import { getDomSourceKey } from '@mache-hangar/lunar-editor-core/source/dom-projection';
import {
  parseAttrs,
  readHtmlAttributes,
} from '@mache-hangar/lunar-editor-core/schema/dom-attributes';
export function parseInlineReviewAttrs(element: HTMLElement) {
  return element.classList.contains('review-change--block')
    ? false
    : parseAttrs()(element);
}

export function parseBlockReviewAttrs(
  element: HTMLElement,
  tag: 'add' | 'del'
) {
  if (!element.classList.contains('review-change--block')) {
    return false;
  }
  return {
    htmlAttrs: readHtmlAttributes(element, ['review-change--block']),
    tag,
    sourceKey: getDomSourceKey(element) || null,
  };
}

export function parsePageMarkerAttrs(element: HTMLElement) {
  const pageNumber = Number(
    element.dataset.pageNumber || element.id.replace('html-page-section-', '')
  );
  return {
    htmlAttrs: readHtmlAttributes(element),
    sourceKey: getDomSourceKey(element) || null,
    inList:
      element.tagName === 'LI' ||
      element.parentElement?.matches('ol, ul') === true,
    pageNumber: Number.isFinite(pageNumber) ? pageNumber : 0,
  };
}

function inlineElementSpec(tagName: string, content = 'inline*'): NodeSpec {
  return {
    attrs: {
      htmlAttrs: { default: {} },
      sourceKey: { default: null },
    },
    content,
    group: 'inline',
    inline: true,
    parseDOM: [{ tag: tagName, getAttrs: parseAttrs() }],
    toDOM: (node): DOMOutputSpec => [tagName, node.attrs.htmlAttrs, 0],
  };
}

const reviewInlineNodes: Record<string, NodeSpec> = {
  review_add: {
    ...inlineElementSpec('add'),
    parseDOM: [{ tag: 'add', priority: 100, getAttrs: parseInlineReviewAttrs }],
  },
  review_del: {
    ...inlineElementSpec('del'),
    parseDOM: [{ tag: 'del', priority: 100, getAttrs: parseInlineReviewAttrs }],
  },
};
const editorStructureNodes: Record<string, NodeSpec> = {
  page_marker: {
    attrs: {
      htmlAttrs: { default: {} },
      inList: { default: false },
      pageNumber: { default: 0 },
      sourceKey: { default: null },
    },
    atom: true,
    group: 'block',
    selectable: false,
    parseDOM: [
      {
        tag: 'div.html-page-section',
        priority: 100,
        getAttrs: (element) => parsePageMarkerAttrs(element as HTMLElement),
      },
      {
        tag: 'li.html-page-section',
        priority: 100,
        getAttrs: (element) => parsePageMarkerAttrs(element as HTMLElement),
      },
    ],
    toDOM: (node): DOMOutputSpec => {
      const pageNumber = Number(node.attrs.pageNumber) || 0;
      return [
        'div',
        node.attrs.htmlAttrs,
        pageNumber ? `Page ${pageNumber}` : '',
      ];
    },
  },
  review_block: {
    attrs: {
      htmlAttrs: { default: {} },
      tag: { default: 'add' },
      sourceKey: { default: null },
    },
    content: 'block+',
    group: 'block',
    parseDOM: [
      {
        tag: 'add',
        priority: 110,
        getAttrs: (element) =>
          parseBlockReviewAttrs(element as HTMLElement, 'add'),
      },
      {
        tag: 'del',
        priority: 110,
        getAttrs: (element) =>
          parseBlockReviewAttrs(element as HTMLElement, 'del'),
      },
    ],
    toDOM: (node): DOMOutputSpec => {
      const htmlAttrs = { ...node.attrs.htmlAttrs };
      htmlAttrs.class = [htmlAttrs.class, 'review-change--block']
        .filter(Boolean)
        .join(' ');
      return [node.attrs.tag, htmlAttrs, 0];
    },
  },
};

export const featureNodes = { ...reviewInlineNodes, ...editorStructureNodes };
