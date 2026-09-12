import type { Node as ProseMirrorNode } from 'prosemirror-model';
import type { NodeView } from 'prosemirror-view';

type HtmlAttributes = Record<string, string>;

function updateHtmlAttributes(element: HTMLElement, attributes: HtmlAttributes) {
  Array.from(element.attributes).forEach((attribute) => {
    if (!(attribute.name in attributes)) {
      element.removeAttribute(attribute.name);
    }
  });

  Object.entries(attributes).forEach(([name, value]) => {
    element.setAttribute(name, value);
  });
}

export class TableNodeView implements NodeView {
  readonly dom: HTMLDivElement;
  readonly contentDOM: HTMLTableElement;

  constructor(node: ProseMirrorNode) {
    this.dom = document.createElement('div');
    this.dom.className = 'lunar-table-scroll';
    this.contentDOM = document.createElement('table');
    this.dom.appendChild(this.contentDOM);
    this.update(node);
  }

  update(node: ProseMirrorNode) {
    if (node.type.name !== 'table') {
      return false;
    }

    updateHtmlAttributes(this.contentDOM, node.attrs.htmlAttrs || {});
    return true;
  }
}
