import { scrollElementWithinContainer } from '@mache-hangar/lunar-editor-core/utils/dom-utils';

export type RemainingChangeCounts = {
  remainingAddCount: number;
  remainingDelCount: number;
};

export function isBefore(left: HTMLElement, right: HTMLElement) {
  return Boolean(
    left.compareDocumentPosition(right) & Node.DOCUMENT_POSITION_FOLLOWING
  );
}

export function findHtmlPageSection(
  container: HTMLElement,
  pageNumber: number
) {
  const exactSection = container.querySelector<HTMLElement>(
    `#html-page-section-${pageNumber}`
  );
  if (exactSection) {
    return exactSection;
  }

  return Array.from(
    container.querySelectorAll<HTMLElement>('.html-page-section')
  )
    .map((section) => ({
      pageNumber: Number(section.id.replace('html-page-section-', '')),
      section,
    }))
    .filter(
      (item) =>
        Number.isFinite(item.pageNumber) && item.pageNumber <= pageNumber
    )
    .sort((left, right) => right.pageNumber - left.pageNumber)[0]?.section;
}

export function updateActivePageMarker(
  container: HTMLElement | undefined,
  activePageNumber: number | undefined,
  shouldScroll: boolean,
  scrollContainer = container
) {
  if (!container || !activePageNumber) {
    return;
  }

  container.querySelectorAll('.html-page-section--active').forEach((node) => {
    node.classList.remove('html-page-section--active');
  });
  container.querySelectorAll('.html-page-marker--active').forEach((node) => {
    node.classList.remove('html-page-marker--active');
  });

  const section = findHtmlPageSection(container, activePageNumber);
  const marker = section?.classList.contains('html-page-marker')
    ? section
    : section?.querySelector<HTMLElement>('.html-page-marker');
  section?.classList.add('html-page-section--active');
  marker?.classList.add('html-page-marker--active');
  if (section && shouldScroll && scrollContainer) {
    scrollElementWithinContainer(scrollContainer, section, {
      behavior: 'smooth',
      block: 'start',
    });
  }
}

export function findPageNumberForElement(
  container: HTMLElement | undefined,
  element: HTMLElement
) {
  if (!container) {
    return undefined;
  }

  return Array.from(
    container.querySelectorAll<HTMLElement>('.html-page-section')
  )
    .filter(
      (section) => section.contains(element) || isBefore(section, element)
    )
    .map((section) =>
      Number(
        section.dataset.pageNumber ||
          section.id.replace('html-page-section-', '')
      )
    )
    .filter((pageNumber) => Number.isFinite(pageNumber))
    .at(-1);
}

export function countRemainingChangesInPage(
  container: HTMLElement | undefined,
  pageNumber?: number
): RemainingChangeCounts {
  if (!container || pageNumber === undefined) {
    return {
      remainingAddCount: container?.querySelectorAll('add').length || 0,
      remainingDelCount: container?.querySelectorAll('del').length || 0,
    };
  }

  const markers = Array.from(
    container.querySelectorAll<HTMLElement>('.html-page-section')
  );
  const markerIndex = markers.findIndex((marker) => {
    const markerPageNumber = Number(
      marker.dataset.pageNumber || marker.id.replace('html-page-section-', '')
    );
    return markerPageNumber === pageNumber;
  });
  const marker = markers[markerIndex];
  const nextMarker = markers[markerIndex + 1];

  if (!marker) {
    return {
      remainingAddCount: 0,
      remainingDelCount: 0,
    };
  }

  const changes = Array.from(
    container.querySelectorAll<HTMLElement>('add, del')
  ).filter((change) => {
    const followsMarker = marker.contains(change) || isBefore(marker, change);
    const beforeNextMarker = !nextMarker || isBefore(change, nextMarker);
    return followsMarker && beforeNextMarker;
  });

  return {
    remainingAddCount: changes.filter((change) => change.tagName === 'ADD')
      .length,
    remainingDelCount: changes.filter((change) => change.tagName === 'DEL')
      .length,
  };
}
