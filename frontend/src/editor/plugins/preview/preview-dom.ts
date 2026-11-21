const unsafePreviewSelector = [
  'script',
  'iframe',
  'object',
  'embed',
  'link',
  'meta',
  'base',
  'form',
  'input',
  'button',
  'textarea',
  'select',
].join(',');

const inlineDataTypeTags = new Set(['SPAN', 'A', 'CTEXT']);

function titleCaseFromSlug(dataType: string) {
  return dataType
    .replace(/[-_]/g, ' ')
    .split(/\s+/)
    .filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
    .join(' ');
}

function readSectionLabel(element: Element, dataType: string) {
  const base = titleCaseFromSlug(dataType);
  const rawAnnotation = element.getAttribute('data-anno');
  if (!rawAnnotation?.trim()) return base;

  try {
    const annotation = JSON.parse(rawAnnotation) as { index?: unknown };
    const index = annotation.index;
    return index === undefined || index === null || String(index).trim() === ''
      ? base
      : `${base} ${String(index).trim()}`;
  } catch {
    return base;
  }
}

function sanitizePreviewDocument(document: Document) {
  document.body
    .querySelectorAll(unsafePreviewSelector)
    .forEach((element) => element.remove());

  document.body.querySelectorAll<HTMLElement>('*').forEach((element) => {
    for (const attribute of Array.from(element.attributes)) {
      const name = attribute.name.toLowerCase();
      const value = attribute.value.trim().toLowerCase();
      if (name.startsWith('on')) {
        element.removeAttribute(attribute.name);
      } else if (
        (name === 'href' || name === 'src' || name === 'xlink:href') &&
        (/^javascript:/i.test(value) || /^data:text\/html/i.test(value))
      ) {
        element.removeAttribute(attribute.name);
      }
    }
  });
}

function addPageNumberMarkers(content: string) {
  return content.replace(
    /<!--\s*page_number\s*:\s*(\d+)\s*-->/gi,
    (_, pageNumber: string) =>
      `<div id="html-page-section-${pageNumber}" class="html-page-section html-page-marker" data-page-number="${pageNumber}">Page ${pageNumber}</div>`
  );
}

function normalizeRowSpansBeforeFullWidthRows(table: HTMLTableElement) {
  const rows = Array.from(table.querySelectorAll<HTMLTableRowElement>('tr'));
  const getCells = (row: HTMLTableRowElement) =>
    Array.from(row.querySelectorAll<HTMLTableCellElement>('th, td'));
  const getSpan = (
    cell: HTMLTableCellElement,
    attribute: 'colspan' | 'rowspan'
  ) => {
    const rawValue = cell.getAttribute(attribute);
    if (rawValue === null) return 1;
    const value = Number(rawValue);
    return Number.isFinite(value) && value >= 0 ? value : 1;
  };
  const colgroupColumnCount = table.querySelectorAll('colgroup col').length;
  const columnCount =
    colgroupColumnCount ||
    Math.max(
      0,
      ...rows.map((row) =>
        getCells(row).reduce(
          (total, cell) => total + getSpan(cell, 'colspan'),
          0
        )
      )
    );
  if (!columnCount) return;

  rows.forEach((row, fullWidthRowIndex) => {
    const cells = getCells(row);
    const onlyCell = cells.length === 1 ? cells[0] : undefined;
    if (!onlyCell || getSpan(onlyCell, 'colspan') < columnCount) return;
    rows
      .slice(0, fullWidthRowIndex)
      .forEach((previousRow, previousRowIndex) => {
        const availableRowSpan = fullWidthRowIndex - previousRowIndex;
        getCells(previousRow).forEach((cell) => {
          const rowSpan = getSpan(cell, 'rowspan');
          if (rowSpan === 0 || rowSpan > availableRowSpan) {
            cell.setAttribute('rowspan', String(availableRowSpan));
          }
        });
      });
  });
}

function prepareScrollableTables(document: Document) {
  document.body.querySelectorAll<HTMLTableElement>('table').forEach((table) => {
    normalizeRowSpansBeforeFullWidthRows(table);
    if (table.parentElement?.closest('table')) return;
    const scrollContainer = document.createElement('div');
    scrollContainer.className = 'html-preview__table-scroll';
    table.parentNode?.insertBefore(scrollContainer, table);
    scrollContainer.append(table);
  });
}

function applySectionLabels(document: Document) {
  document.body.querySelectorAll('[data-type]').forEach((element) => {
    if (inlineDataTypeTags.has(element.tagName.toUpperCase())) return;
    const dataType = element.getAttribute('data-type')?.trim();
    if (dataType) {
      element.setAttribute(
        'data-section-label',
        readSectionLabel(element, dataType)
      );
    }
  });
}

function applyRootSections(
  document: Document,
  collapsedIndexes: ReadonlySet<number>
) {
  let index = 0;
  Array.from(document.body.children).forEach((root) => {
    const rootElement = root as HTMLElement;
    const dataType = rootElement.dataset.type?.trim();
    if (!dataType || dataType === 'reference_sentences') return;

    const label =
      rootElement.dataset.sectionLabel || titleCaseFromSlug(dataType);
    const collapsed = collapsedIndexes.has(index);
    const body = document.createElement('div');
    body.className = 'html-preview__section-body';
    body.hidden = collapsed;
    while (rootElement.firstChild) body.appendChild(rootElement.firstChild);

    const header = document.createElement('div');
    header.className = 'html-preview__section-header';
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'html-preview__section-toggle';
    toggle.dataset.previewSectionIndex = String(index);
    toggle.setAttribute('aria-expanded', String(!collapsed));
    toggle.setAttribute(
      'aria-label',
      `${collapsed ? 'Expand' : 'Collapse'} ${label}`
    );
    const title = document.createElement('span');
    title.className = 'html-preview__section-title';
    title.textContent = label;
    header.append(toggle, title);

    rootElement.classList.add('html-preview__section');
    rootElement.dataset.previewSectionIndex = String(index);
    while (rootElement.firstChild)
      rootElement.removeChild(rootElement.firstChild);
    rootElement.append(header, body);
    index += 1;
  });
}

export function prepareHtmlPreview(
  content: string,
  collapsedIndexes: ReadonlySet<number> = new Set()
) {
  const document = new DOMParser().parseFromString(
    addPageNumberMarkers(content || ''),
    'text/html'
  );
  sanitizePreviewDocument(document);
  prepareScrollableTables(document);
  applySectionLabels(document);
  applyRootSections(document, collapsedIndexes);
  return document.body.innerHTML;
}
