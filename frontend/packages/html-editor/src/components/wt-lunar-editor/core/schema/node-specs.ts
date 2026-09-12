import {
  type DOMOutputSpec,
  type NodeSpec,
  Schema,
} from 'prosemirror-model';
import { getDomSourceKey } from '../source/dom-projection';
import {
  parseAttrs,
  parseBlockReviewAttrs,
  parseInlineReviewAttrs,
  parseMathAttrs,
  parsePageMarkerAttrs,
  readHtmlAttributes,
} from './dom-attributes';
import {
  HTML_SPECIALIZED_TAGS,
  htmlElementTag,
  isHtmlBlockElement,
  isHtmlBlockVoidTag,
  isHtmlInlineElement,
  isHtmlInlineVoidTag,
  isHtmlRawTag,
} from './html-content-model';
import { sourceWhitespaceBlocks } from './source-whitespace';

function elementSpec(tagName: string, content = 'inline*'): NodeSpec {
  const getAttributes = parseAttrs();
  return {
    attrs: {
      htmlAttrs: { default: {} },
      sourceKey: { default: null },
    },
    content,
    group: 'block',
    parseDOM: [
      {
        tag: tagName,
        priority: 60,
        preserveWhitespace: true,
        getAttrs: (element) => (
          sourceWhitespaceBlocks.has(element as HTMLElement)
            ? getAttributes(element as HTMLElement)
            : false
        ),
      },
      { tag: tagName, getAttrs: getAttributes },
    ],
    toDOM: (node): DOMOutputSpec => [tagName, node.attrs.htmlAttrs, 0],
  };
}

function aliasedTextBlockSpec(tagNames: string[]): NodeSpec {
  const defaultTag = tagNames[0];
  const getAttributes = parseAttrs();
  const readAttributes = (element: HTMLElement) => ({
    ...getAttributes(element),
    localName: htmlElementTag(element),
  });

  return {
    attrs: {
      htmlAttrs: { default: {} },
      localName: { default: defaultTag },
      sourceKey: { default: null },
    },
    content: 'inline*',
    group: 'block',
    parseDOM: tagNames.flatMap((tagName) => ([
      {
        tag: tagName,
        priority: 60,
        preserveWhitespace: true,
        getAttrs: (element: HTMLElement) => (
          sourceWhitespaceBlocks.has(element)
            ? readAttributes(element)
            : false
        ),
      },
      {
        tag: tagName,
        getAttrs: (element: HTMLElement) => readAttributes(element),
      },
    ])),
    toDOM: (node): DOMOutputSpec => [
      tagNames.includes(node.attrs.localName)
        ? node.attrs.localName
        : defaultTag,
      node.attrs.htmlAttrs,
      0,
    ],
  };
}

function containerSpec(tagName: string, content = 'block*'): NodeSpec {
  return elementSpec(tagName, content);
}

function leafSpec(tagName: string, inline = false): NodeSpec {
  return {
    attrs: {
      htmlAttrs: { default: {} },
      sourceKey: { default: null },
    },
    group: inline ? 'inline' : 'block',
    inline,
    atom: true,
    parseDOM: [{ tag: tagName, getAttrs: parseAttrs() }],
    toDOM: (node): DOMOutputSpec => [tagName, node.attrs.htmlAttrs],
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

function fallbackAttrs(element: HTMLElement) {
  return {
    htmlAttrs: readHtmlAttributes(element),
    localName: htmlElementTag(element),
    sourceKey: getDomSourceKey(element) || null,
  };
}

function fallbackContentSpec(group: 'block' | 'inline'): NodeSpec {
  const inline = group === 'inline';
  return {
    attrs: {
      htmlAttrs: { default: {} },
      localName: { default: inline ? 'span' : 'div' },
      sourceKey: { default: null },
    },
    content: inline ? 'inline*' : 'block*',
    group,
    inline,
    parseDOM: [{
      tag: '*',
      priority: 1,
      getAttrs: (element) => {
        const htmlElement = element as HTMLElement;
        const tag = htmlElementTag(htmlElement);
        if (
          HTML_SPECIALIZED_TAGS.has(tag) ||
          isHtmlRawTag(tag) ||
          isHtmlInlineVoidTag(tag) ||
          isHtmlBlockVoidTag(tag) ||
          (inline
            ? !isHtmlInlineElement(htmlElement)
            : !isHtmlBlockElement(htmlElement))
        ) {
          return false;
        }
        return fallbackAttrs(htmlElement);
      },
    }],
    toDOM: (node): DOMOutputSpec => [
      node.attrs.localName || (inline ? 'span' : 'div'),
      node.attrs.htmlAttrs,
      0,
    ],
  };
}

function fallbackLeafSpec(group: 'block' | 'inline'): NodeSpec {
  const inline = group === 'inline';
  return {
    attrs: {
      htmlAttrs: { default: {} },
      localName: { default: inline ? 'span' : 'div' },
      sourceKey: { default: null },
    },
    group,
    inline,
    atom: true,
    parseDOM: [{
      tag: '*',
      priority: 2,
      getAttrs: (element) => {
        const htmlElement = element as HTMLElement;
        const tag = htmlElementTag(htmlElement);
        if (
          HTML_SPECIALIZED_TAGS.has(tag) ||
          isHtmlRawTag(tag) ||
          (inline
            ? !isHtmlInlineVoidTag(tag)
            : !isHtmlBlockVoidTag(tag))
        ) {
          return false;
        }
        return fallbackAttrs(htmlElement);
      },
    }],
    toDOM: (node): DOMOutputSpec => [
      node.attrs.localName || (inline ? 'span' : 'div'),
      node.attrs.htmlAttrs,
    ],
  };
}

const documentNodes: Record<string, NodeSpec> = {
  doc: { content: 'block*' },
  text: { group: 'inline' },
};

const textBlockNodes: Record<string, NodeSpec> = {
  paragraph: aliasedTextBlockSpec(['p', 'para']),
  heading_1: elementSpec('h1'),
  heading_2: elementSpec('h2'),
  heading_3: elementSpec('h3'),
  heading_4: elementSpec('h4'),
  heading_5: elementSpec('h5'),
  heading_6: elementSpec('h6'),
  blockquote: containerSpec('blockquote'),
  code_block: {
    ...elementSpec('pre', 'text*'),
    code: true,
    marks: '',
    parseDOM: [{ tag: 'pre', preserveWhitespace: 'full', getAttrs: parseAttrs() }],
  },
};

const mathNodes: Record<string, NodeSpec> = {
  math_block: {
    attrs: {
      htmlAttrs: { default: {} },
      latex: { default: '' },
      sourceKey: { default: null },
    },
    atom: true,
    group: 'block',
    isolating: true,
    parseDOM: [
      {
        tag: 'p[data-type="math"][data-display="block"]',
        priority: 100,
        getAttrs: (element) => parseMathAttrs(element as HTMLElement),
      },
    ],
    toDOM: (node): DOMOutputSpec => [
      'p',
      {
        ...node.attrs.htmlAttrs,
        'data-type': 'math',
        'data-display': 'block',
        'data-latex': node.attrs.latex || '',
      },
    ],
  },
  math_inline: {
    attrs: {
      htmlAttrs: { default: {} },
      latex: { default: '' },
      sourceKey: { default: null },
    },
    atom: true,
    group: 'inline',
    inline: true,
    isolating: true,
    parseDOM: [
      {
        tag: 'span[data-type="math"][data-display="inline"]',
        priority: 100,
        getAttrs: (element) => parseMathAttrs(element as HTMLElement),
      },
    ],
    toDOM: (node): DOMOutputSpec => [
      'span',
      {
        ...node.attrs.htmlAttrs,
        'data-type': 'math',
        'data-display': 'inline',
        'data-latex': node.attrs.latex || '',
      },
    ],
  },
};

const inlineAndLeafNodes: Record<string, NodeSpec> = {
  horizontal_rule: leafSpec('hr'),
  hard_break: leafSpec('br', true),
  image: leafSpec('img', true),
  review_add: {
    ...inlineElementSpec('add'),
    parseDOM: [{ tag: 'add', priority: 100, getAttrs: parseInlineReviewAttrs }],
  },
  review_del: {
    ...inlineElementSpec('del'),
    parseDOM: [{ tag: 'del', priority: 100, getAttrs: parseInlineReviewAttrs }],
  },
  cnode_inline_void: fallbackLeafSpec('inline'),
  cnode_inline: fallbackContentSpec('inline'),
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
        getAttrs: (element) => parseBlockReviewAttrs(element as HTMLElement, 'add'),
      },
      {
        tag: 'del',
        priority: 110,
        getAttrs: (element) => parseBlockReviewAttrs(element as HTMLElement, 'del'),
      },
    ],
    toDOM: (node): DOMOutputSpec => {
      const htmlAttrs = { ...node.attrs.htmlAttrs };
      htmlAttrs.class = [htmlAttrs.class, 'review-change--block'].filter(Boolean).join(' ');
      return [node.attrs.tag, htmlAttrs, 0];
    },
  },
};

const containerNodes: Record<string, NodeSpec> = {
  preserved_div: containerSpec('div'),
  preserved_section: containerSpec('section'),
  cnode_block: fallbackContentSpec('block'),
  list_item: {
    ...containerSpec('li', 'block*'),
    defining: true,
  },
};

const tableNodes: Record<string, NodeSpec> = {
  table: containerSpec(
    'table',
    'caption? colgroup* table_head? table_body* table_foot? table_row*',
  ),
  caption: containerSpec('caption'),
  colgroup: containerSpec('colgroup', 'col*'),
  col: leafSpec('col'),
  table_head: containerSpec('thead', 'table_row+'),
  table_body: containerSpec('tbody', 'table_row+'),
  table_foot: containerSpec('tfoot', 'table_row+'),
  table_row: containerSpec('tr', '(table_header | table_cell)+'),
  table_header: containerSpec('th', 'block+'),
  table_cell: containerSpec('td', 'block+'),
};

const nodes: Record<string, NodeSpec> = {
  ...documentNodes,
  ...textBlockNodes,
  ...mathNodes,
  ...inlineAndLeafNodes,
  ...editorStructureNodes,
  ...containerNodes,
  ...tableNodes,
};

export const lunarSchema = new Schema({ nodes });
