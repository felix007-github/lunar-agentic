import {
  queryElementById,
  scrollElementWithinContainer,
} from '@mache-hangar/lunar-editor-core/utils/dom-utils';
import type { RichEditorElementPathItem } from '../../runtime/utils/types';

export const SELECTION_LINK_PARAM = 'richEditorTextId';

const linkName = 'rich-editor__selection-link-target';

function getElementFromNode(node: Node | null) {
  if (!node) {
    return undefined;
  }

  return node instanceof HTMLElement ? node : node.parentElement || undefined;
}

function isGeneratedEditorElement(element: HTMLElement) {
  return (
    element.classList.contains('review-change-actions') ||
    element.classList.contains('html-page-section') ||
    Boolean(element.dataset.htmlEditorArtifact)
  );
}

function getMeaningfulElementFromNode(
  node: Node | null,
  editorEl: HTMLElement
) {
  let element = getElementFromNode(node);
  while (element && element !== editorEl && isGeneratedEditorElement(element)) {
    element = element.parentElement || undefined;
  }
  return element;
}

export function findClosestElementId(node: Node | null, editorEl: HTMLElement) {
  let element = getMeaningfulElementFromNode(node, editorEl);

  while (element && element !== editorEl) {
    if (element.id) {
      return element.id;
    }

    element = element.parentElement || undefined;
  }

  return '';
}

function getElementIndexWithinExportedParent(element: HTMLElement) {
  const siblings = Array.from(element.parentElement?.children || []).filter(
    (sibling) => {
      return (
        sibling instanceof HTMLElement && !isGeneratedEditorElement(sibling)
      );
    }
  );
  return siblings.indexOf(element);
}

export function getElementPathFromRoot(
  node: Node | null,
  editorEl: HTMLElement | undefined
): RichEditorElementPathItem[] {
  if (!editorEl) {
    return [];
  }

  const path: RichEditorElementPathItem[] = [];
  let element = getMeaningfulElementFromNode(node, editorEl);

  while (element && element !== editorEl) {
    if (!isGeneratedEditorElement(element)) {
      const index = getElementIndexWithinExportedParent(element);
      if (index < 0) {
        return [];
      }
      path.unshift({
        tagName: element.tagName.toLowerCase(),
        index,
      });
    }

    element = element.parentElement || undefined;
  }

  return path;
}

export function getSelectionTargetId(
  editorEl: HTMLElement | undefined,
  selection: Selection | null
) {
  if (
    !editorEl ||
    !selection ||
    selection.rangeCount === 0 ||
    selection.isCollapsed
  ) {
    return '';
  }

  const range = selection.getRangeAt(0);
  return (
    findClosestElementId(range.endContainer, editorEl) ||
    findClosestElementId(range.startContainer, editorEl)
  );
}

export function createSelectionTargetUrl(targetId: string) {
  const url = new URL(window.location.href);
  url.searchParams.set(SELECTION_LINK_PARAM, targetId);
  return url.toString();
}

function getExportedElementChildren(element: HTMLElement) {
  return Array.from(element.children).filter((child): child is HTMLElement => {
    return child instanceof HTMLElement && !isGeneratedEditorElement(child);
  });
}

export function findElementByPathFromRoot(
  editorEl: HTMLElement | undefined,
  path: RichEditorElementPathItem[] | undefined
) {
  if (!editorEl || !path?.length) {
    return undefined;
  }

  let current: HTMLElement = editorEl;
  for (const item of path) {
    const match = getExportedElementChildren(current)[item.index];
    if (!match || match.tagName.toLowerCase() !== item.tagName) {
      return undefined;
    }
    current = match;
  }

  return current;
}

function findElementByText(
  editorEl: HTMLElement | undefined,
  text: string | undefined
) {
  const query = text?.replace(/\s+/g, ' ').trim();
  if (!editorEl || !query) {
    return undefined;
  }

  const matches = Array.from(
    editorEl.querySelectorAll<HTMLElement>('*')
  ).filter((element) => {
    if (isGeneratedEditorElement(element)) {
      return false;
    }
    return element.textContent?.replace(/\s+/g, ' ').trim().includes(query);
  });

  return (
    matches.find((element) => {
      return !getExportedElementChildren(element).some((child) => {
        return child.textContent?.replace(/\s+/g, ' ').trim().includes(query);
      });
    }) || matches.at(-1)
  );
}

export function findRichEditorTargetElement(
  editorEl: HTMLElement | undefined,
  target:
    | {
        targetId?: string;
        targetPath?: RichEditorElementPathItem[];
        targetText?: string;
      }
    | undefined
) {
  if (!editorEl || !target) {
    return undefined;
  }

  return (
    (target.targetId
      ? queryElementById(editorEl, target.targetId)
      : undefined) ||
    findElementByPathFromRoot(editorEl, target.targetPath) ||
    findElementByText(editorEl, target.targetText)
  );
}

export function getSelectionTargetIdFromUrl() {
  try {
    return (
      new URL(window.location.href).searchParams.get(SELECTION_LINK_PARAM) || ''
    );
  } catch {
    return '';
  }
}

export function scrollToSelectionTarget(
  editorEl: HTMLElement | undefined,
  scrollContainer: HTMLElement | undefined,
  targetId: string
) {
  if (!editorEl || !targetId) {
    return false;
  }

  const target = queryElementById(editorEl, targetId);
  if (!target) {
    return false;
  }

  if (scrollContainer) {
    scrollElementWithinContainer(scrollContainer, target, {
      behavior: 'smooth',
      block: 'center',
    });
  } else {
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  target.classList.add(linkName);
  window.setTimeout(() => {
    target.classList.remove(linkName);
  }, 2000);

  return true;
}

export function scrollToRichEditorTarget(
  editorEl: HTMLElement | undefined,
  scrollContainer: HTMLElement | undefined,
  target:
    | {
        targetId?: string;
        targetPath?: RichEditorElementPathItem[];
        targetText?: string;
      }
    | undefined
) {
  if (!editorEl || !target) {
    return false;
  }

  const targetElement = findRichEditorTargetElement(editorEl, target);

  if (!targetElement) {
    return false;
  }

  if (scrollContainer) {
    scrollElementWithinContainer(scrollContainer, targetElement, {
      block: 'center',
    });
  } else {
    targetElement.scrollIntoView({ block: 'center' });
  }

  targetElement.classList.add(linkName);
  window.setTimeout(() => {
    targetElement.classList.remove(linkName);
  }, 2000);

  return true;
}
