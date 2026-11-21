import { queryElementById } from '@mache-hangar/lunar-editor-core/utils/dom-utils';
import type { EditorScrollPosition } from './types';

function getMaximumScrollTop(container: HTMLElement) {
  return Math.max(0, container.scrollHeight - container.clientHeight);
}

function findViewportAnchor(container: HTMLElement, contentRoot: HTMLElement) {
  const viewport = container.getBoundingClientRect();
  let bestMatch: { distance: number; element: HTMLElement } | undefined;

  contentRoot.querySelectorAll<HTMLElement>('[id]').forEach((element) => {
    if (
      !element.id ||
      element.id.startsWith('html-page-section-') ||
      element.dataset.htmlEditorArtifact
    ) {
      return;
    }

    const bounds = element.getBoundingClientRect();
    if (
      bounds.width === 0 ||
      bounds.height === 0 ||
      bounds.bottom <= viewport.top ||
      bounds.top >= viewport.bottom
    ) {
      return;
    }

    const distance = Math.abs(bounds.top - viewport.top);
    if (!bestMatch || distance < bestMatch.distance) {
      bestMatch = { distance, element };
    }
  });

  return bestMatch?.element;
}

export function captureEditorScrollPosition(
  container?: HTMLElement,
  contentRoot = container
): EditorScrollPosition {
  if (!container || !contentRoot) {
    return {};
  }

  const maximumScrollTop = getMaximumScrollTop(container);
  const anchor = findViewportAnchor(container, contentRoot);
  const position: EditorScrollPosition = {
    left: container.scrollLeft,
    top: container.scrollTop,
    topRatio: maximumScrollTop > 0 ? container.scrollTop / maximumScrollTop : 0,
  };

  if (anchor) {
    position.anchorId = anchor.id;
    position.anchorOffset =
      anchor.getBoundingClientRect().top -
      container.getBoundingClientRect().top;
  }

  return position;
}

export function restoreEditorScrollPosition(
  container: HTMLElement | undefined,
  position: EditorScrollPosition | undefined,
  contentRoot = container
) {
  if (!container || !position) {
    return false;
  }

  const anchor =
    position.anchorId && contentRoot
      ? queryElementById(contentRoot, position.anchorId)
      : undefined;
  let top: number;

  if (anchor) {
    const currentOffset =
      anchor.getBoundingClientRect().top -
      container.getBoundingClientRect().top;
    top = container.scrollTop + currentOffset - (position.anchorOffset ?? 0);
  } else if (position.topRatio !== undefined) {
    top = getMaximumScrollTop(container) * position.topRatio;
  } else {
    top = position.top ?? 0;
  }

  container.scrollTo({
    left: position.left ?? container.scrollLeft,
    top: Math.max(0, Math.min(getMaximumScrollTop(container), top)),
    behavior: 'auto',
  });
  return true;
}
