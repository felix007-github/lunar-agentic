import {
  Component,
  Element,
  Event,
  EventEmitter,
  h,
  Host,
  Method,
  Prop,
  State,
  Watch,
} from '@stencil/core';
import type { EditorView } from 'prosemirror-view';
import {
  EMPTY_LUNAR_HISTORY_STATE,
  getLunarHistoryState,
  runLunarHistoryCommand,
  type LunarHistoryState,
} from './core/history';
import { clearEditorSelection } from '@/utils/dom-utils';
import {
  captureEditorScrollPosition,
  restoreEditorScrollPosition,
} from '@/utils/editor-scroll-position';
import { resolveEditorClick } from './core/editor-click';
import {
  countRemainingChangesInPage,
  findPageNumberForElement,
  updateActivePageMarker,
} from './core/markers/page-markers';
import {
  EMPTY_SELECTION_MENU_STATE,
  type SelectionMenuState,
} from './core/selection/selection-menu';
import { SelectionMenuController } from './core/selection/selection-menu-controller';
import {
  EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  getLunarSelectionFormattingState,
  toggleLunarInlineFormatting,
  type LunarSelectionFormattingTagName,
  type LunarSelectionFormattingState,
} from './core/selection/selection-formatting';
import {
  createSelectionTargetUrl,
  findClosestElementId,
  findRichEditorTargetElement,
  getElementPathFromRoot,
  getSelectionTargetIdFromUrl,
  scrollToRichEditorTarget,
  scrollToSelectionTarget,
} from './core/selection/selection-link';
import type {
  EditorScrollPosition,
  ReviewChangeResolvedDetail,
  RichEditorNodeClickDetail,
  SelectionMenuAction,
  SelectionMenuActionDetail,
} from '@/utils/types';
import { SelectionMenu } from './core/selection/selection-menu-view';
import { clearLunarTargetHighlight, expandLunarSectionsAt, highlightLunarTarget } from './core/decorations';
import {
  acceptAiEditPreview as acceptCoreAiEditPreview,
  createAiEditorContext,
  createAiRetrievalCatalog,
  discardAiEditPreview,
  findAiEditPreviewChangeElement,
  findAiEditNodePosition,
  getAiEditPreviewSnapshot,
  holdAiSelection as holdCoreAiSelection,
  releaseAiSelection as releaseCoreAiSelection,
  showAiEditPreview,
  type AiEditPreviewActionResult,
  type AiEditNodeReference,
  type AiEditPreviewSnapshot,
  type AiEditorContextResult,
  type AiRetrievalCatalogResult,
  type CreateAiEditPreviewResult,
  type CreateAiEditorContextOptions,
} from './core/ai';
import { applyLunarReviewAction, resolveLunarReviewClickTarget } from './core/review';
import {
  createLunarEditor,
  getLunarEditorSourceCommit,
  getLunarEditorSourceHtml,
  getLunarEditorSourceSnapshot,
  getLunarEditorSourceStatus,
  setLunarEditorHtml,
} from './core/lunar-editor';
import {
  getLunarSourceExportErrorDetail,
  type LunarSourceExportErrorDetail,
  type LunarSourceCommit,
  type LunarSourceSnapshot,
  type LunarSourceStatusDetail,
} from './core/source';
import type { LunarSourceVersion } from '@/utils/types';

@Component({
  tag: 'wt-lunar-editor',
  styleUrl: './wt-lunar-editor.scss',
  shadow: false,
})
export class WtLunarEditor {
  @Element() hostEl!: HTMLElement;
  @Prop() content = '';
  @Prop() sourceVersion?: LunarSourceVersion;
  @Prop() readonly = false;
  @Prop() activePageNumber?: number;
  @Prop() scrollToPageToken?: number;
  @Prop() editorClass = 'rich-editor__document';
  @Prop() showPageMarkers = false;

  @Event() pageSectionClick!: EventEmitter<number>;
  @Event() reviewChangeResolved!: EventEmitter<ReviewChangeResolvedDetail>;
  @Event() selectionMenuAction!: EventEmitter<SelectionMenuActionDetail>;
  @Event() editorNodeClick!: EventEmitter<RichEditorNodeClickDetail>;
  @Event() sourceStateChange!: EventEmitter<LunarSourceStatusDetail>;
  @Event() sourceExportError!: EventEmitter<LunarSourceExportErrorDetail>;
  @Event() aiEditPreviewChange!: EventEmitter<AiEditPreviewSnapshot>;
  @Event() historyStateChange!: EventEmitter<LunarHistoryState>;
  @Event() selectionFormattingChange!:
    EventEmitter<LunarSelectionFormattingState>;

  @State() selectionToolbar: SelectionMenuState = EMPTY_SELECTION_MENU_STATE;

  private mountEl?: HTMLDivElement;
  private view?: EditorView;
  private applyingContent = false;
  private changed = false;
  private appliedContent = '';
  private appliedSourceVersion?: LunarSourceVersion;
  private sourceStatusSignature = '';
  private hasScrolledToSelectionTarget = false;
  private targetHighlightTimer?: number;
  private selectionMenuController = new SelectionMenuController({
    getHostEl: () => this.hostEl,
    getEditorEl: () => this.view?.dom,
    getState: () => this.selectionToolbar,
    setState: (state) => {
      this.selectionToolbar = state;
    },
  });

  componentDidLoad() {
    if (!this.mountEl) {
      return;
    }
    const sourceVersion = this.getInputSourceVersion();
    this.appliedContent = this.content;
    this.appliedSourceVersion = sourceVersion;
    this.view = createLunarEditor(this.mountEl, {
      editable: () => !this.readonly,
      editorClass: () => this.editorClass,
      html: this.content,
      sourceGeneration: sourceVersion.generation,
      sourceRevision: sourceVersion.revision,
      onDocChanged: () => {
        if (!this.applyingContent) {
          this.changed = true;
        }
      },
      onAiEditPreviewChange: (detail) => this.aiEditPreviewChange.emit(detail),
      onHistoryStateChange: () => this.publishHistoryState(),
      onSelectionFormattingChange: (detail) =>
        this.selectionFormattingChange.emit(detail),
      onSourceStateChange: (detail) => this.publishSourceStatus(detail),
    });
    this.publishSourceStatus();
    this.publishSelectionFormattingState();
    this.publishHistoryState();
    this.selectionMenuController.connect();
    this.updateActivePageMarker(false);
    this.scrollToUrlSelectionTarget();
  }

  disconnectedCallback() {
    if (this.targetHighlightTimer !== undefined) {
      window.clearTimeout(this.targetHighlightTimer);
    }
    this.selectionMenuController.disconnect();
    clearEditorSelection(this.view?.dom);
    this.view?.destroy();
    this.view = undefined;
  }

  @Watch('content')
  onContentChange() {
    this.applySourceInput();
  }

  @Watch('sourceVersion')
  onSourceVersionChange() {
    this.applySourceInput();
  }

  @Watch('readonly')
  onReadonlyChange() {
    this.view?.setProps({ editable: () => !this.readonly });
    this.publishHistoryState();
    this.view?.dom
      .querySelectorAll<HTMLElement>('math-field.lunar-math-field')
      .forEach((mathfield) => {
        mathfield.toggleAttribute('read-only', this.readonly);
      });
  }

  @Watch('editorClass')
  onEditorClassChange() {
    this.view?.setProps({
      attributes: { class: `${this.editorClass} lunar-editor__document` },
    });
  }

  @Watch('activePageNumber')
  onActivePageNumberChange() {
    this.updateActivePageMarker(false);
  }

  @Watch('scrollToPageToken')
  onScrollToPageTokenChange() {
    this.updateActivePageMarker(true);
  }

  @Watch('showPageMarkers')
  onShowPageMarkersChange() {
    this.updateActivePageMarker(false);
  }

  @Method()
  async getHtml() {
    try {
      return this.view
        ? getLunarEditorSourceHtml(this.view)
        : this.content || '';
    } catch (error) {
      this.sourceExportError.emit(getLunarSourceExportErrorDetail(error));
      throw error;
    }
  }

  @Method()
  async getSourceCommit(): Promise<LunarSourceCommit | undefined> {
    return this.view
      ? getLunarEditorSourceCommit(this.view)
      : undefined;
  }

  @Method()
  async setHtml(value: string) {
    this.setEditorHtml(value || '');
  }

  @Method()
  async setSourceInput(
    value: string,
    sourceVersion: LunarSourceVersion,
  ) {
    this.setEditorHtml(
      value || '',
      sourceVersion.revision,
      sourceVersion.generation,
    );
  }

  @Method()
  async getSourceState(): Promise<LunarSourceSnapshot | undefined> {
    return getLunarEditorSourceSnapshot(this.view);
  }

  @Method()
  async getSelectionFormattingState(): Promise<LunarSelectionFormattingState> {
    return this.view
      ? getLunarSelectionFormattingState(this.view.state)
      : EMPTY_LUNAR_SELECTION_FORMATTING_STATE;
  }

  @Method()
  async getHistoryState(): Promise<LunarHistoryState> {
    return this.readonly ? EMPTY_LUNAR_HISTORY_STATE : getLunarHistoryState(this.view?.state);
  }

  @Method()
  async undo(): Promise<boolean> {
    return this.runHistory('undo');
  }

  @Method()
  async redo(): Promise<boolean> {
    return this.runHistory('redo');
  }

  private runHistory(action: 'undo' | 'redo') {
    if (!this.view || this.readonly) return false;
    const applied = runLunarHistoryCommand(this.view, action);
    if (applied) this.view.focus();
    return applied;
  }

  private publishHistoryState() {
    this.historyStateChange.emit(this.readonly ? EMPTY_LUNAR_HISTORY_STATE : getLunarHistoryState(this.view?.state));
  }

  @Method()
  async toggleInlineFormatting(
    tagName: LunarSelectionFormattingTagName,
  ): Promise<boolean> {
    if (!this.view || this.readonly) {
      return false;
    }
    const result = toggleLunarInlineFormatting(this.view, tagName);
    if (result.kind !== 'applied') {
      return false;
    }
    this.view.focus();
    return true;
  }

  @Method()
  async getAiContext(
    options: CreateAiEditorContextOptions = {},
  ): Promise<AiEditorContextResult> {
    return createAiEditorContext(this.view?.state, options);
  }

  @Method()
  async getAiRetrievalCatalog(): Promise<AiRetrievalCatalogResult> {
    return createAiRetrievalCatalog(this.view?.state);
  }

  @Method()
  async holdAiSelection(): Promise<boolean> {
    return this.view ? holdCoreAiSelection(this.view) : false;
  }

  @Method()
  async releaseAiSelection(): Promise<boolean> {
    return this.view ? releaseCoreAiSelection(this.view) : false;
  }

  @Method()
  async previewAiEditProposal(
    proposal: unknown,
    requestId: string,
  ): Promise<CreateAiEditPreviewResult> {
    if (!this.view) {
      return {
        kind: 'rejected',
        code: 'source-state-unavailable',
        message: 'Lunar editor view is not available.',
        requestId,
      };
    }
    return showAiEditPreview(this.view, proposal, { requestId });
  }

  @Method()
  async getAiEditPreview(): Promise<AiEditPreviewSnapshot> {
    return getAiEditPreviewSnapshot(this.view?.state);
  }

  @Method()
  async revealAiEditPreviewChange(operationId: string): Promise<boolean> {
    const targetElement = findAiEditPreviewChangeElement(
      this.view,
      operationId,
    );
    if (!targetElement) {
      return false;
    }

    targetElement.scrollIntoView({
      behavior: 'smooth',
      block: 'center',
      inline: 'nearest',
    });
    this.highlightTarget(targetElement);
    return true;
  }

  @Method()
  async acceptAiEditPreview(): Promise<AiEditPreviewActionResult> {
    return this.view
      ? acceptCoreAiEditPreview(this.view)
      : { kind: 'missing' };
  }

  @Method()
  async revealAiEditNode(reference: AiEditNodeReference): Promise<boolean> {
    if (!this.view) return false;
    const position = findAiEditNodePosition(this.view.state.doc, reference);
    if (position === undefined) return false;
    expandLunarSectionsAt(this.view, position);
    const element = this.view.nodeDOM(position);
    if (!(element instanceof HTMLElement)) return false;
    element.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'nearest' });
    this.highlightTarget(element);
    return true;
  }

  @Method()
  async rejectAiEditPreview(): Promise<AiEditPreviewActionResult> {
    return this.view
      ? discardAiEditPreview(this.view)
      : { kind: 'missing' };
  }

  @Method()
  async restoreLastSynchronizedSource() {
    const sourceState = getLunarEditorSourceSnapshot(this.view);
    if (!sourceState) {
      return false;
    }
    this.setEditorHtml(
      sourceState.html,
      sourceState.sourceVersion.revision,
      sourceState.sourceVersion.generation,
    );
    return true;
  }

  @Method()
  async countRemainingChangeTags() {
    return this.view?.dom.querySelectorAll('add, del').length || 0;
  }

  @Method()
  async focusFirstRemainingChange() {
    const change = this.view?.dom.querySelector<HTMLElement>('add, del');
    change?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    change?.classList.add('review-change--attention');
    if (change) {
      window.setTimeout(() => change.classList.remove('review-change--attention'), 1600);
    }
  }

  @Method()
  async revealTarget(target: RichEditorNodeClickDetail) {
    const targetElement = findRichEditorTargetElement(this.view?.dom, target);
    const didReveal = scrollToRichEditorTarget(
      this.view?.dom,
      this.getEditorScrollContainer(),
      target,
    );
    if (didReveal && targetElement) {
      this.highlightTarget(targetElement);
    }
    return didReveal;
  }

  @Method()
  async revealActivePage() {
    this.updateActivePageMarker(true);
  }

  @Method()
  async getCurrentRevealTarget(): Promise<RichEditorNodeClickDetail> {
    if (!this.view) {
      return {};
    }

    const { from } = this.view.state.selection;
    const dom = this.view.domAtPos(from).node;
    const targetNode = dom instanceof HTMLElement
      ? dom
      : dom.parentElement;
    const targetId = findClosestElementId(targetNode, this.view.dom);
    const targetPath = getElementPathFromRoot(targetNode, this.view.dom);
    const targetText = this.getSelectionTargetText(from);

    return {
      targetId: targetId || undefined,
      targetPath: targetPath.length ? targetPath : undefined,
      targetText: targetText || undefined,
    };
  }

  @Method()
  async getScrollPosition() {
    const container = this.getEditorScrollContainer();
    return captureEditorScrollPosition(container, this.view?.dom);
  }

  @Method()
  async restoreScrollPosition(position: EditorScrollPosition) {
    restoreEditorScrollPosition(
      this.getEditorScrollContainer(),
      position,
      this.view?.dom,
    );
  }

  private getEditorScrollContainer() {
    return this.view?.dom;
  }

  private highlightTarget(targetElement: HTMLElement) {
    if (!this.view || !highlightLunarTarget(this.view, targetElement)) {
      return;
    }
    if (this.targetHighlightTimer !== undefined) {
      window.clearTimeout(this.targetHighlightTimer);
    }
    this.targetHighlightTimer = window.setTimeout(() => {
      if (this.view) {
        clearLunarTargetHighlight(this.view);
      }
      this.targetHighlightTimer = undefined;
    }, 2000);
  }

  @Method()
  async isChanged() {
    return this.changed;
  }

  @Method()
  async markClean() {
    this.changed = false;
  }

  private getInputSourceVersion(): LunarSourceVersion {
    return this.sourceVersion || { generation: 0, revision: 0 };
  }

  private applySourceInput() {
    const value = this.content || '';
    const sourceVersion = this.getInputSourceVersion();
    if (
      value === this.appliedContent &&
      sourceVersion.generation === this.appliedSourceVersion?.generation &&
      sourceVersion.revision === this.appliedSourceVersion?.revision
    ) {
      return;
    }
    this.setEditorHtml(value, sourceVersion.revision, sourceVersion.generation);
  }

  private setEditorHtml(
    value: string,
    sourceRevision = 0,
    sourceGeneration = 0,
  ) {
    if (!this.view) {
      return;
    }
    this.applyingContent = true;
    setLunarEditorHtml(this.view, value, sourceRevision, sourceGeneration);
    this.appliedContent = value;
    this.appliedSourceVersion = {
      generation: sourceGeneration,
      revision: sourceRevision,
    };
    this.changed = false;
    this.applyingContent = false;
    this.publishSourceStatus();
    this.publishSelectionFormattingState();
    this.publishHistoryState();
    this.updateActivePageMarker(false);
    this.scrollToUrlSelectionTarget();
  }

  private publishSelectionFormattingState() {
    this.selectionFormattingChange.emit(
      this.view
        ? getLunarSelectionFormattingState(this.view.state)
        : EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
    );
  }

  private publishSourceStatus(
    detail = getLunarEditorSourceStatus(this.view),
  ) {
    if (!detail) {
      return;
    }
    const signature = JSON.stringify({
      status: detail.status,
      diagnostics: detail.diagnostics,
    });
    if (signature === this.sourceStatusSignature) {
      return;
    }
    this.sourceStatusSignature = signature;
    this.sourceStateChange.emit(detail);
  }

  private updateActivePageMarker(shouldScroll: boolean) {
    if (!this.showPageMarkers) {
      this.view?.dom
        .querySelectorAll(
          '.html-page-section--active, .html-page-marker--active',
        )
        .forEach(node => {
          node.classList.remove(
            'html-page-section--active',
            'html-page-marker--active',
          );
        });
      return;
    }
    updateActivePageMarker(
      this.view?.dom,
      this.activePageNumber,
      shouldScroll,
      this.getEditorScrollContainer(),
    );
  }

  private scrollToUrlSelectionTarget() {
    if (this.hasScrolledToSelectionTarget) {
      return;
    }
    const targetId = getSelectionTargetIdFromUrl();
    if (!targetId) {
      return;
    }
    window.requestAnimationFrame(() => {
      this.hasScrolledToSelectionTarget = scrollToSelectionTarget(
        this.view?.dom,
        this.getEditorScrollContainer(),
        targetId,
      );
    });
  }

  private getClickTargetText(event: MouseEvent) {
    const position = this.view?.posAtCoords({ left: event.clientX, top: event.clientY })?.pos;
    if (this.view && position !== undefined) {
      return this.getSelectionTargetText(position);
    }

    const element = event.target instanceof HTMLElement
      ? event.target
      : event.target instanceof Node
        ? event.target.parentElement
        : undefined;
    return element?.textContent?.replace(/\s+/g, ' ').trim().slice(0, 160) || '';
  }

  private getSelectionTargetText(position: number) {
    if (!this.view) {
      return '';
    }

    const resolvedPosition = this.view.state.doc.resolve(position);
    const textBefore = resolvedPosition.nodeBefore?.isText
      ? resolvedPosition.nodeBefore.text || ''
      : '';
    const textAfter = resolvedPosition.nodeAfter?.isText
      ? resolvedPosition.nodeAfter.text || ''
      : '';
    const isInsideText = resolvedPosition.textOffset > 0;
    const text = isInsideText ? `${textBefore}${textAfter}` : textAfter || textBefore;
    const offset = isInsideText ? textBefore.length : textAfter ? 0 : textBefore.length;

    if (!text) {
      return '';
    }

    return text
      .slice(Math.max(0, offset - 48), Math.min(text.length, offset + 48))
      .replace(/\s+/g, ' ')
      .trim();
  }

  private handleSelectionMenuAction(action: SelectionMenuAction) {
    if (!this.selectionToolbar.selectedText) {
      return;
    }
    const url = action === 'link' && this.selectionToolbar.targetId
      ? createSelectionTargetUrl(this.selectionToolbar.targetId)
      : undefined;
    this.selectionMenuAction.emit({
      action,
      selectedText: this.selectionToolbar.selectedText,
      targetId: this.selectionToolbar.targetId || undefined,
      url,
    });
    this.selectionMenuController.hide();
  }

  private handleEditorClick(event: MouseEvent) {
    if (!this.view) {
      return;
    }

    const eventTarget = event.target as HTMLElement;
    const actionElement = eventTarget.closest<HTMLElement>('[data-review-action]');
    if (actionElement) {
      const target = resolveLunarReviewClickTarget(actionElement, this.view.state.doc);
      if (target) {
        event.preventDefault();
        event.stopPropagation();
        const changeElement = actionElement.closest<HTMLElement>('add, del') || actionElement;
        const pageNumber = findPageNumberForElement(this.view.dom, changeElement);
        if (applyLunarReviewAction(this.view, target)) {
          this.changed = true;
          window.requestAnimationFrame(() => {
            this.reviewChangeResolved.emit({
              action: target.action,
              changeId: target.changeId,
              pairedChangeId: target.pairedChangeId,
              pageNumber,
              ...countRemainingChangesInPage(this.view?.dom, pageNumber),
            });
          });
        }
        return;
      }
    }

    const targetId = findClosestElementId(event.target as Node | null, this.view.dom);
    const targetPath = getElementPathFromRoot(event.target as Node | null, this.view.dom);
    const targetText = this.getClickTargetText(event);
    if (targetId || targetPath.length || targetText) {
      this.editorNodeClick.emit({
        targetId: targetId || undefined,
        targetPath: targetPath.length ? targetPath : undefined,
        targetText: targetText || undefined,
      });
    }

    const clickResult = resolveEditorClick(event, this.view.dom);
    if (clickResult.type === 'page-section') {
      this.pageSectionClick.emit(clickResult.pageNumber);
    }
  }

  render() {
    return (
      <Host
        class={{
          'lunar-editor-host': true,
          'rich-editor-host': true,
          'lunar-editor-host--show-page-markers': this.showPageMarkers,
        }}
      >
        <div
          ref={(element) => {
            this.mountEl = element as HTMLDivElement;
          }}
          class="lunar-editor__mount"
          onClick={(event) => this.handleEditorClick(event)}
          onKeyUp={this.selectionMenuController.onEditorKeyUp}
          onMouseDown={this.selectionMenuController.onEditorMouseDown}
          onMouseUp={this.selectionMenuController.onEditorMouseUp}
        ></div>
        <SelectionMenu
          state={this.selectionToolbar}
          onAction={(action) => this.handleSelectionMenuAction(action)}
        />
      </Host>
    );
  }
}
