import {
  DOMParser as ProseMirrorDOMParser,
  type Node as ProseMirrorNode,
} from 'prosemirror-model';
import {
  removeEditorArtifactElements,
  removeReviewActionElements,
} from '@/utils/review-dom';
import { createSourceDomProjection } from '../source/dom-projection';
import type { SourceDocument } from '../source/model';
import { parseSourceHtml } from '../source/parser';
import {
  createLunarSourceMap,
  createSourceTextPositionReferences,
  type LunarSourceMap,
} from '../source/source-map';
import { wrapDirectContainerInlineContent } from './generated-container';
import { isHtmlBlockElement } from './html-content-model';
import { lunarSchema } from './node-specs';
import { preserveSourceWhitespace } from './source-whitespace';

function prepareHtmlForParsing(sourceDocument: SourceDocument) {
  const projection = createSourceDomProjection(sourceDocument);
  removeEditorArtifactElements(projection.root);
  removeReviewActionElements(projection.root);
  projection.root.querySelectorAll<HTMLElement>('.review-change--block').forEach((element) => {
    element.classList.remove('review-change--block');
    if (!element.getAttribute('class')?.trim()) {
      element.removeAttribute('class');
    }
  });
  projection.root.querySelectorAll<HTMLElement>('add, del').forEach((element) => {
    element.classList.toggle(
      'review-change--block',
      Array.from(element.children).some((child) => (
        isHtmlBlockElement(child)
      )),
    );
  });
  wrapDirectContainerInlineContent(projection.root);
  preserveSourceWhitespace(sourceDocument, projection.textBindings);
  return projection;
}

export type LunarHtmlProjection = {
  doc: ProseMirrorNode;
  sourceDocument: SourceDocument;
  sourceMap: LunarSourceMap;
};

export function projectLunarHtml(
  value: string,
  sourceRevision = 0,
): LunarHtmlProjection {
  const sourceDocument = {
    ...parseSourceHtml(value || ''),
    revision: sourceRevision,
  };
  return projectLunarSourceDocument(sourceDocument);
}

export function projectLunarSourceDocument(
  sourceDocument: SourceDocument,
): LunarHtmlProjection {
  const domProjection = prepareHtmlForParsing(sourceDocument);
  const positions = createSourceTextPositionReferences(
    sourceDocument,
    domProjection.textBindings,
  );
  const doc = ProseMirrorDOMParser.fromSchema(lunarSchema).parse(
    domProjection.root,
  );
  return {
    doc,
    sourceDocument,
    sourceMap: createLunarSourceMap(sourceDocument, doc, positions),
  };
}

export function parseLunarHtml(value: string): ProseMirrorNode {
  return projectLunarHtml(value).doc;
}
