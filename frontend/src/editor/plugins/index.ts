import { createMathExtension } from '@mache-hangar/lunar-editor-react/extensions/math';
import { createTableExtension, type TableState } from '@mache-hangar/lunar-editor-react/extensions/table';
import type { EditorExtension } from '@mache-hangar/lunar-editor-core/extensions';
import { isHtmlBlockElement } from '@mache-hangar/lunar-editor-core/schema';
import { featureNodes } from '../runtime/schema/feature-nodes';
import {
  removeEditorArtifactElements,
  removeReviewActionElements,
  getCleanReviewDomHtml,
} from '../runtime/utils/review-dom';
import { stripEditorArtifacts } from '../runtime/utils/html-handler';
import { getReviewOperationSteps } from './review/review-operation-step';
import { compileSourceReviewTransaction } from '../runtime/source/review-compiler';
import {
  createLunarDecorationsPlugin,
  createLunarTargetHighlightPlugin,
} from './decorations';
import {
  createAiEditPreviewPlugin,
  createAiSelectionAnchorPlugin,
  getAiEditPreviewState,
  getAiEditPreviewSnapshot,
  type AiEditPreviewSnapshot,
} from './ai';
const attr = (
  element: Parameters<NonNullable<EditorExtension['omitSourceElement']>>[0],
  name: string
) => element.attributes.find((attribute) => attribute.name === name)?.value;
export function createLunarAgentExtensions(
  onPreview?: (detail: AiEditPreviewSnapshot) => void,
  onTableStateChange?: (detail: TableState) => void
): EditorExtension[] {
  return [
    {
      name: 'lunar-agent-review',
      nodes: {
        review_add: { ...featureNodes.review_add, sourceUnitBoundary: true },
        review_del: { ...featureNodes.review_del, sourceUnitBoundary: true },
        review_block: {
          ...featureNodes.review_block,
          sourceUnitBoundary: true,
        },
      },
      prepareDom(root) {
        removeReviewActionElements(root);
        root
          .querySelectorAll<HTMLElement>('.review-change--block')
          .forEach((element) => {
            element.classList.remove('review-change--block');
            if (!element.getAttribute('class')?.trim())
              element.removeAttribute('class');
          });
        root
          .querySelectorAll<HTMLElement>('add, del')
          .forEach((element) =>
            element.classList.toggle(
              'review-change--block',
              Array.from(element.children).some(isHtmlBlockElement)
            )
          );
      },
      containerPolicy: {
        isContentBlock: (element) =>
          ['add', 'del'].includes(element.localName) &&
          element.classList.contains('review-change--block'),
      },
      serializeDom: (container) => getCleanReviewDomHtml(container),
      omitSourceElement: (element) =>
        attr(element, 'data-conversion-critic-review-nav-ui') !== undefined ||
        (attr(element, 'class') || '')
          .split(/\s+/)
          .includes('review-change-actions'),
      compileTransaction(_state, transaction, source) {
        const steps = getReviewOperationSteps(transaction),
          step = steps[steps.length - 1];
        if (step?.direction !== 'apply') return;
        const result = compileSourceReviewTransaction(
          transaction,
          source.document,
          source.sourceMap,
          step.operation.operationId,
          step.sourceTargets
        );
        return result.kind === 'compiled'
          ? result
          : {
              kind: 'fallback',
              operationId: step.operation.operationId,
              diagnostic: { code: result.code, message: result.message },
            };
      },
    },
    {
      name: 'lunar-agent-pages',
      nodes: { page_marker: featureNodes.page_marker },
      prepareDom: removeEditorArtifactElements,
      containerPolicy: {
        exclude: (element) => element.classList.contains('html-page-section'),
      },
      serializeDom: (container, options, html) =>
        stripEditorArtifacts(html ?? container.innerHTML, {
          preservePageMarkers: options.purpose === 'mutation',
        }),
      omitSourceElement: (element) =>
        (attr(element, 'class') || '')
          .split(/\s+/)
          .includes('html-page-section'),
    },
    createMathExtension(),
    createTableExtension({ onStateChange: onTableStateChange }),
    {
      name: 'lunar-agent-document-presentation',
      plugins: () => [
        createLunarDecorationsPlugin(),
        createLunarTargetHighlightPlugin(),
      ],
    },
    {
      name: 'lunar-agent-ai',
      plugins: () => [
        createAiSelectionAnchorPlugin(),
        createAiEditPreviewPlugin(),
      ],
      onTransaction(previous, next) {
        const before = getAiEditPreviewState(previous),
          after = getAiEditPreviewState(next);
        if (
          before?.preview !== after?.preview ||
          before?.stale !== after?.stale
        )
          onPreview?.(getAiEditPreviewSnapshot(next));
      },
    },
  ];
}
