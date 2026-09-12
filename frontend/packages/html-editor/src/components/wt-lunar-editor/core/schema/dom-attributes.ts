import { getDomSourceKey } from '../source/dom-projection';

type HtmlAttributes = Record<string, string>;

export function readHtmlAttributes(
  element: HTMLElement,
  omittedClasses: string[] = [],
): HtmlAttributes {
  const attributes = Object.fromEntries(
    Array.from(element.attributes).map((attribute) => [attribute.name, attribute.value]),
  );
  if (omittedClasses.length && attributes.class) {
    attributes.class = attributes.class
      .split(/\s+/)
      .filter((className) => className && !omittedClasses.includes(className))
      .join(' ');
    if (!attributes.class) {
      delete attributes.class;
    }
  }
  return attributes;
}

export function parseAttrs(omittedClasses: string[] = []) {
  return (element: HTMLElement) => ({
    htmlAttrs: readHtmlAttributes(element, omittedClasses),
    sourceKey: getDomSourceKey(element) || null,
  });
}

export function parseInlineReviewAttrs(element: HTMLElement) {
  return element.classList.contains('review-change--block')
    ? false
    : parseAttrs()(element);
}

export function parseBlockReviewAttrs(element: HTMLElement, tag: 'add' | 'del') {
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
    element.dataset.pageNumber || element.id.replace('html-page-section-', ''),
  );
  return {
    htmlAttrs: readHtmlAttributes(element),
    sourceKey: getDomSourceKey(element) || null,
    inList: element.tagName === 'LI' || element.parentElement?.matches('ol, ul') === true,
    pageNumber: Number.isFinite(pageNumber) ? pageNumber : 0,
  };
}

export function parseMathAttrs(element: HTMLElement) {
  const htmlAttrs = readHtmlAttributes(element);
  delete htmlAttrs['data-type'];
  delete htmlAttrs['data-display'];
  delete htmlAttrs['data-latex'];

  return {
    htmlAttrs,
    latex: element.dataset.latex || '',
    sourceKey: getDomSourceKey(element) || null,
  };
}
