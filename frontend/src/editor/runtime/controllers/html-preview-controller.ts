import { prepareHtmlPreview } from '../../plugins/preview/preview-dom';
import {
  captureEditorScrollPosition,
  restoreEditorScrollPosition,
} from '../utils/editor-scroll-position';
import type { EditorScrollPosition } from '../utils/types';
import {
  ControllerEvent,
  EditorController,
} from '@mache-hangar/lunar-editor-core/controllers/controller';

export class HtmlPreviewController extends EditorController {
  content = '';

  activePageNumber?: number;

  scrollToPageToken?: number;

  showChangedText = true;

  showPageMarkers = false;

  pageSectionClick = new ControllerEvent<number>();

  documentEl?: HTMLDivElement;

  activePageElement?: HTMLElement | null;

  handledScrollToPageToken?: number;

  collapsedSectionIndexes = new Set<number>();

  preparedContent?: string;

  preparedHtml = '';

  handleContentChange() {
    this.collapsedSectionIndexes.clear();
    this.preparedContent = undefined;
    this.activePageElement = undefined;
    this.handledScrollToPageToken = undefined;
  }

  afterRender() {
    const activePageNumber = this.showPageMarkers
      ? this.activePageNumber
      : undefined;
    const nextActivePage = activePageNumber
      ? this.documentEl?.querySelector<HTMLElement>(
          `#html-page-section-${activePageNumber}`
        )
      : undefined;
    if (this.activePageElement !== nextActivePage) {
      this.activePageElement?.classList.remove(
        'html-page-marker--active',
        'html-page-section--active'
      );
      nextActivePage?.classList.add(
        'html-page-marker--active',
        'html-page-section--active'
      );
      this.activePageElement = nextActivePage;
    }

    if (
      this.scrollToPageToken &&
      activePageNumber &&
      this.handledScrollToPageToken !== this.scrollToPageToken
    ) {
      this.handledScrollToPageToken = this.scrollToPageToken;
      nextActivePage?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  async getScrollPosition() {
    return captureEditorScrollPosition(this.documentEl);
  }

  async restoreScrollPosition(position: EditorScrollPosition) {
    restoreEditorScrollPosition(this.documentEl, position);
  }

  handleClick(event: MouseEvent) {
    const target = event.target;
    if (!(target instanceof Element)) return;

    const sectionToggle = target.closest<HTMLElement>(
      '[data-preview-section-index]'
    );
    if (sectionToggle?.classList.contains('html-preview__section-toggle')) {
      const index = Number(sectionToggle.dataset.previewSectionIndex);
      if (Number.isInteger(index)) {
        event.preventDefault();
        const collapsed = !this.collapsedSectionIndexes.has(index);
        if (collapsed) this.collapsedSectionIndexes.add(index);
        else this.collapsedSectionIndexes.delete(index);

        sectionToggle.setAttribute('aria-expanded', String(!collapsed));
        const section = sectionToggle.closest<HTMLElement>(
          '.html-preview__section'
        );
        const sectionTitle = section?.querySelector(
          '.html-preview__section-title'
        )?.textContent;
        sectionToggle.setAttribute(
          'aria-label',
          `${collapsed ? 'Expand' : 'Collapse'} ${sectionTitle || 'section'}`
        );
        const sectionBody = section?.querySelector<HTMLElement>(
          '.html-preview__section-body'
        );
        if (sectionBody) sectionBody.hidden = collapsed;
      }
      return;
    }

    const pageMarker = target.closest<HTMLElement>('.html-page-section');
    const pageNumber = Number(pageMarker?.dataset.pageNumber);
    if (Number.isFinite(pageNumber) && pageNumber > 0) {
      this.pageSectionClick.emit(pageNumber);
      return;
    }

    const anchor = target.closest<HTMLAnchorElement>('a[href^="#"]');
    const targetId = anchor?.getAttribute('href')?.slice(1);
    const anchorTarget = targetId
      ? Array.from(
          this.documentEl?.querySelectorAll<HTMLElement>('[id]') ?? []
        ).find((element) => element.id === targetId)
      : undefined;
    if (anchor && anchorTarget) {
      event.preventDefault();
      anchorTarget.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  dispose() {
    super.dispose();
  }
  getPreparedHtml() {
    if (this.preparedContent !== this.content) {
      this.preparedContent = this.content;
      this.preparedHtml = prepareHtmlPreview(this.content);
    }
    return this.preparedHtml;
  }
  updateProps(
    next: Partial<
      Pick<
        HtmlPreviewController,
        | 'content'
        | 'activePageNumber'
        | 'scrollToPageToken'
        | 'showChangedText'
        | 'showPageMarkers'
      >
    >
  ) {
    const tasks: Promise<unknown>[] = [];
    const changed = new Set<string>();
    if (
      Object.prototype.hasOwnProperty.call(next, 'content') &&
      !Object.is(this.content, next.content)
    ) {
      this.content = next.content!;
      changed.add('content');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'activePageNumber') &&
      !Object.is(this.activePageNumber, next.activePageNumber)
    ) {
      this.activePageNumber = next.activePageNumber!;
      changed.add('activePageNumber');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'scrollToPageToken') &&
      !Object.is(this.scrollToPageToken, next.scrollToPageToken)
    ) {
      this.scrollToPageToken = next.scrollToPageToken!;
      changed.add('scrollToPageToken');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'showChangedText') &&
      !Object.is(this.showChangedText, next.showChangedText)
    ) {
      this.showChangedText = next.showChangedText!;
      changed.add('showChangedText');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'showPageMarkers') &&
      !Object.is(this.showPageMarkers, next.showPageMarkers)
    ) {
      this.showPageMarkers = next.showPageMarkers!;
      changed.add('showPageMarkers');
    }
    if (changed.has('content'))
      tasks.push(Promise.resolve(this.handleContentChange()));
    if (changed.size) this.notifyView();
    return Promise.all(tasks).then(() => undefined);
  }
}
