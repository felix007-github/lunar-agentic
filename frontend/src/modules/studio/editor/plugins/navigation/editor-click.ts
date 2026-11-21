import { handleFootnoteAnchorClick } from '@mache-hangar/lunar-editor-core/utils/dom-utils';

export type EditorClickResult =
  | { type: 'handled' }
  | { type: 'page-section'; pageNumber: number }
  | { type: 'none' };

export function resolveEditorClick(
  event: MouseEvent,
  editorEl: HTMLElement | undefined
): EditorClickResult {
  if (handleFootnoteAnchorClick(event, editorEl)) {
    return { type: 'handled' };
  }

  const eventTarget = event.target as HTMLElement;
  const pageSection = eventTarget.closest<HTMLElement>('.html-page-section');
  const pageNumber = Number(pageSection?.dataset.pageNumber);
  if (!Number.isFinite(pageNumber)) {
    return { type: 'none' };
  }

  event.preventDefault();
  event.stopPropagation();
  return {
    type: 'page-section',
    pageNumber,
  };
}
