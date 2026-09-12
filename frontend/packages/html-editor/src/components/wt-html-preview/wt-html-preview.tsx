import {
  Component,
  Event,
  EventEmitter,
  h,
  Host,
  Method,
  Prop,
  Watch,
} from '@stencil/core';
import {
  captureEditorScrollPosition,
  restoreEditorScrollPosition,
} from '@/utils/editor-scroll-position';
import type { EditorScrollPosition } from '@/utils/types';
import { prepareHtmlPreview } from './preview-dom';

@Component({
  tag: 'wt-html-preview',
  styleUrl: 'wt-html-preview.scss',
  shadow: false,
})
export class WtHtmlPreview {
  @Prop() content = '';
  @Prop() activePageNumber?: number;
  @Prop() scrollToPageToken?: number;
  @Prop() showChangedText = true;
  @Prop() showPageMarkers = false;

  @Event() pageSectionClick!: EventEmitter<number>;

  private documentEl?: HTMLDivElement;
  private activePageElement?: HTMLElement | null;
  private handledScrollToPageToken?: number;
  private collapsedSectionIndexes = new Set<number>();
  private preparedContent?: string;
  private preparedHtml = '';

  @Watch('content')
  handleContentChange() {
    this.collapsedSectionIndexes.clear();
    this.preparedContent = undefined;
    this.activePageElement = undefined;
    this.handledScrollToPageToken = undefined;
  }

  componentDidRender() {
    const activePageNumber = this.showPageMarkers
      ? this.activePageNumber
      : undefined;
    const nextActivePage = activePageNumber
      ? this.documentEl?.querySelector<HTMLElement>(
          `#html-page-section-${activePageNumber}`,
        )
      : undefined;
    if (this.activePageElement !== nextActivePage) {
      this.activePageElement?.classList.remove(
        'html-page-marker--active',
        'html-page-section--active',
      );
      nextActivePage?.classList.add(
        'html-page-marker--active',
        'html-page-section--active',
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

  @Method()
  async getScrollPosition() {
    return captureEditorScrollPosition(this.documentEl);
  }

  @Method()
  async restoreScrollPosition(position: EditorScrollPosition) {
    restoreEditorScrollPosition(this.documentEl, position);
  }

  private handleClick(event: MouseEvent) {
    const target = event.target;
    if (!(target instanceof Element)) return;

    const sectionToggle = target.closest<HTMLElement>(
      '[data-preview-section-index]',
    );
    if (sectionToggle?.classList.contains('html-preview__section-toggle')) {
      const index = Number(sectionToggle.dataset.previewSectionIndex);
      if (Number.isInteger(index)) {
        event.preventDefault();
        const collapsed = !this.collapsedSectionIndexes.has(index);
        if (collapsed) this.collapsedSectionIndexes.add(index);
        else this.collapsedSectionIndexes.delete(index);

        sectionToggle.setAttribute('aria-expanded', String(!collapsed));
        const section = sectionToggle.closest<HTMLElement>('.html-preview__section');
        const sectionTitle = section?.querySelector('.html-preview__section-title')
          ?.textContent;
        sectionToggle.setAttribute(
          'aria-label',
          `${collapsed ? 'Expand' : 'Collapse'} ${sectionTitle || 'section'}`,
        );
        const sectionBody = section?.querySelector<HTMLElement>(
          '.html-preview__section-body',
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
      ? Array.from(this.documentEl?.querySelectorAll<HTMLElement>('[id]') ?? []).find(
          element => element.id === targetId,
        )
      : undefined;
    if (anchor && anchorTarget) {
      event.preventDefault();
      anchorTarget.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  render() {
    if (this.preparedContent !== this.content) {
      this.preparedContent = this.content;
      this.preparedHtml = prepareHtmlPreview(this.content);
    }

    return (
      <Host class="html-preview-host">
        {this.content ? (
          <div
            ref={element => {
              this.documentEl = element;
            }}
            class={{
              'html-preview__document': true,
              'html-preview__document--show-changed-text': this.showChangedText,
              'html-preview__document--show-page-markers': this.showPageMarkers,
            }}
            onClick={event => this.handleClick(event)}
            innerHTML={this.preparedHtml}
          />
        ) : (
          <div class="html-preview__empty">No HTML preview</div>
        )}
      </Host>
    );
  }
}
