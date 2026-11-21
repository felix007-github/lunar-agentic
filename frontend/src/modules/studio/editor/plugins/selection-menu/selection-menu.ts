import { getSelectionTargetId } from './selection-link';

export type SelectionMenuState = {
  visible: boolean;
  left: number;
  top: number;
  selectedText: string;
  targetId: string;
};

export const EMPTY_SELECTION_MENU_STATE: SelectionMenuState = {
  visible: false,
  left: 0,
  top: 0,
  selectedText: '',
  targetId: '',
};

export type SelectionMenuListeners = {
  onSelectionChange: () => void;
  onMouseUp: () => void;
  onResize: () => void;
};

const SELECTION_MENU_WIDTH = 60;
const SELECTION_MENU_HEIGHT = 32;

export function registerSelectionMenuListeners(
  listeners: SelectionMenuListeners
) {
  document.addEventListener('selectionchange', listeners.onSelectionChange);
  document.addEventListener('mouseup', listeners.onMouseUp);
  window.addEventListener('resize', listeners.onResize);

  return () => {
    document.removeEventListener(
      'selectionchange',
      listeners.onSelectionChange
    );
    document.removeEventListener('mouseup', listeners.onMouseUp);
    window.removeEventListener('resize', listeners.onResize);
  };
}

export function findSelectionScrollContainer(
  editorEl: HTMLElement | undefined
) {
  let element = editorEl?.parentElement;

  while (element && element !== document.body) {
    const style = window.getComputedStyle(element);
    const overflow = `${style.overflow}${style.overflowY}${style.overflowX}`;
    const canScroll = /(auto|scroll|overlay)/.test(overflow);
    if (canScroll && element.scrollHeight > element.clientHeight) {
      return element;
    }

    element = element.parentElement;
  }

  return undefined;
}

export function selectionBelongsToEditor(
  editorEl: HTMLElement | undefined,
  selection: Selection
) {
  if (!editorEl || selection.rangeCount === 0 || selection.isCollapsed) {
    return false;
  }

  const range = selection.getRangeAt(0);
  const commonAncestor = range.commonAncestorContainer;
  return editorEl.contains(commonAncestor) || commonAncestor === editorEl;
}

function getSelectionAnchorRect(range: Range) {
  const rects = Array.from(range.getClientRects()).filter(
    (rect) => rect.width > 0 && rect.height > 0
  );
  return rects.at(-1) || range.getBoundingClientRect();
}

export function getSelectionMenuState(
  hostEl: HTMLElement,
  editorEl: HTMLElement | undefined,
  selection: Selection | null,
  scrollContainer: HTMLElement | undefined
): SelectionMenuState {
  if (
    !selection ||
    !selectionBelongsToEditor(editorEl, selection) ||
    !editorEl
  ) {
    return EMPTY_SELECTION_MENU_STATE;
  }

  const selectedText = selection.toString().trim();
  if (!selectedText) {
    return EMPTY_SELECTION_MENU_STATE;
  }

  const range = selection.getRangeAt(0);
  const rect = getSelectionAnchorRect(range);
  const hostRect = hostEl.getBoundingClientRect();
  const editorRect = (scrollContainer || editorEl).getBoundingClientRect();

  if (
    rect.width === 0 ||
    rect.height === 0 ||
    rect.bottom < editorRect.top ||
    rect.top > editorRect.bottom ||
    rect.right < editorRect.left ||
    rect.left > editorRect.right
  ) {
    return EMPTY_SELECTION_MENU_STATE;
  }

  return {
    visible: true,
    left: Math.max(SELECTION_MENU_WIDTH + 4, rect.right - hostRect.left),
    top: Math.max(0, rect.top - hostRect.top - SELECTION_MENU_HEIGHT - 8),
    selectedText,
    targetId: getSelectionTargetId(editorEl, selection),
  };
}
