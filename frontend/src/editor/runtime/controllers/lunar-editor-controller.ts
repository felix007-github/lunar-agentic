import type { EditorView } from '@mache-hangar/lunar-editor-core/pm';
import { getTableState, runTableCommand, type TableCommand, type TableState } from '@mache-hangar/lunar-editor-react/extensions/table';
import {
  acceptAiEditPreview as acceptCoreAiEditPreview,
  createAiEditorContext,
  createAiRetrievalCatalog,
  discardAiEditPreview,
  findAiEditNodePosition,
  findAiEditPreviewChangeElement,
  getAiEditPreviewSnapshot,
  holdAiSelection as holdCoreAiSelection,
  releaseAiSelection as releaseCoreAiSelection,
  showAiEditPreview,
  type AiEditNodeReference,
  type AiEditPreviewActionResult,
  type AiEditPreviewSnapshot,
  type AiEditorContextResult,
  type AiRetrievalCatalogResult,
  type CreateAiEditPreviewResult,
  type CreateAiEditorContextOptions,
} from '../../plugins/ai/index';
import {
  citationHighlightAttribute,
  clearLunarTargetHighlight,
  expandLunarSectionsAt,
  highlightLunarCitation,
  highlightLunarTarget,
} from '../../plugins/decorations/index';
import { resolveEditorClick } from '../../plugins/navigation/editor-click';
import {
  EMPTY_LUNAR_HISTORY_STATE,
  getLunarHistoryState,
  runLunarHistoryCommand,
  type LunarHistoryState,
} from '@mache-hangar/lunar-editor-core/history';
import {
  createLunarEditor,
  getLunarEditorSourceCommit,
  getLunarEditorSourceHtml,
  getLunarEditorSourceSnapshot,
  getLunarEditorSourceStatus,
  setLunarEditorHtml,
} from '../lunar-editor';
import {
  countRemainingChangesInPage,
  findPageNumberForElement,
  updateActivePageMarker,
} from '../../plugins/pages/page-markers';
import {
  applyLunarReviewAction,
  resolveLunarReviewClickTarget,
} from '../../plugins/review/index';
import {
  EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  getLunarSelectionFormattingState,
  toggleLunarInlineFormatting,
  type LunarSelectionFormattingState,
  type LunarSelectionFormattingTagName,
} from '@mache-hangar/lunar-editor-core/selection/selection-formatting';
import {
  createSelectionTargetUrl,
  findClosestElementId,
  findRichEditorTargetElement,
  getElementPathFromRoot,
  getSelectionTargetIdFromUrl,
  scrollToRichEditorTarget,
  scrollToSelectionTarget,
} from '../../plugins/selection-menu/selection-link';
import {
  EMPTY_SELECTION_MENU_STATE,
  type SelectionMenuState,
} from '../../plugins/selection-menu/selection-menu';
import { SelectionMenuController } from '../../plugins/selection-menu/selection-menu-controller';
import {
  getLunarSourceExportErrorDetail,
  type LunarSourceCommit,
  type LunarSourceExportErrorDetail,
  type LunarSourceSnapshot,
  type LunarSourceStatusDetail,
} from '../source/index';
import { clearEditorSelection } from '@mache-hangar/lunar-editor-core/utils/dom-utils';
import {
  captureEditorScrollPosition,
  restoreEditorScrollPosition,
} from '../utils/editor-scroll-position';
import type {
  EditorScrollPosition,
  LunarSourceVersion,
  ReviewChangeResolvedDetail,
  RichEditorNodeClickDetail,
  RichEditorTarget,
  SelectionMenuAction,
  SelectionMenuActionDetail,
} from '../utils/types';
import {
  ControllerEvent,
  EditorController,
} from '@mache-hangar/lunar-editor-core/controllers/controller';

export class LunarEditorController extends EditorController {
  hostEl!: HTMLElement;

  content = '';

  sourceVersion?: LunarSourceVersion;

  readonly = false;

  activePageNumber?: number;

  scrollToPageToken?: number;

  editorClass = 'rich-editor__document';

  showPageMarkers = false;

  pageSectionClick = new ControllerEvent<number>();

  reviewChangeResolved = new ControllerEvent<ReviewChangeResolvedDetail>();

  selectionMenuAction = new ControllerEvent<SelectionMenuActionDetail>();

  editorNodeClick = new ControllerEvent<RichEditorNodeClickDetail>();

  sourceStateChange = new ControllerEvent<LunarSourceStatusDetail>(true);

  sourceExportError = new ControllerEvent<LunarSourceExportErrorDetail>();

  aiEditPreviewChange = new ControllerEvent<AiEditPreviewSnapshot>(true);

  historyStateChange = new ControllerEvent<LunarHistoryState>(true);
  tableStateChange = new ControllerEvent<TableState>(true);

  selectionFormattingChange =
    new ControllerEvent<LunarSelectionFormattingState>(true);

  private _selectionToolbar: SelectionMenuState = EMPTY_SELECTION_MENU_STATE;
  get selectionToolbar() {
    return this._selectionToolbar;
  }
  set selectionToolbar(value: SelectionMenuState) {
    if (Object.is(this._selectionToolbar, value)) return;
    this._selectionToolbar = value;
    this.notifyView();
  }

  mountEl?: HTMLDivElement;

  view?: EditorView;

  applyingContent = false;

  changed = false;

  appliedContent = '';

  appliedSourceVersion?: LunarSourceVersion;

  sourceStatusSignature = '';

  hasScrolledToSelectionTarget = false;

  targetHighlightTimer?: number;

  selectionMenuController = new SelectionMenuController({
    getHostEl: () => this.hostEl,
    getEditorEl: () => this.view?.dom,
    getState: () => this.selectionToolbar,
    setState: (state) => {
      this.selectionToolbar = state;
    },
  });

  connect() {
    if (this.view) return;
    if (!this.mountEl) {
      return;
    }
    const sourceVersion = this.getInputSourceVersion();
    this.changed = false;
    this.sourceStatusSignature = '';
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
      onTableStateChange: (detail) => this.tableStateChange.emit(detail),
      onHistoryStateChange: () => this.publishHistoryState(),
      onSelectionFormattingChange: (detail) =>
        this.selectionFormattingChange.emit(detail),
      onSourceStateChange: (detail) => this.publishSourceStatus(detail),
    });
    const view = this.view;
    const dispatchTransaction = view.props.dispatchTransaction;
    view.setProps({
      dispatchTransaction: (transaction) => {
        // Keep selection/navigation transactions while blocking changes from
        // history shortcuts and node views even if their controls were focused.
        if (this.readonly && transaction.docChanged) return;
        if (dispatchTransaction) dispatchTransaction.call(view, transaction);
        else view.updateState(view.state.apply(transaction));
      },
    });
    this.publishSourceStatus();
    this.publishSelectionFormattingState();
    this.publishHistoryState();
    if (!this.readonly) this.selectionMenuController.connect();
    this.updateActivePageMarker(false);
    this.scrollToUrlSelectionTarget();
  }

  dispose() {
    super.dispose();
    if (this.targetHighlightTimer !== undefined) {
      this.clearDelay(this.targetHighlightTimer);
    }
    this.selectionMenuController.disconnect();
    clearEditorSelection(this.view?.dom);
    this.view?.destroy();
    this.view = undefined;
  }

  onContentChange() {
    this.applySourceInput();
  }

  onSourceVersionChange() {
    this.applySourceInput();
  }

  onReadonlyChange() {
    if (!this.view) return;
    this.view.setProps({ editable: () => !this.readonly });
    if (this.readonly) {
      this.selectionMenuController.disconnect();
      this.selectionMenuController.hide();
    } else {
      this.selectionMenuController.connect();
    }
    this.publishHistoryState();
    this.tableStateChange.emit(getTableState(this.view));
    this.view?.dom
      .querySelectorAll<HTMLElement>('math-field.lunar-math-field')
      .forEach((mathfield) => {
        mathfield.toggleAttribute('read-only', this.readonly);
      });
  }

  onEditorClassChange() {
    this.view?.setProps({
      attributes: { class: `${this.editorClass} lunar-editor__document` },
    });
  }

  onActivePageNumberChange() {
    this.updateActivePageMarker(false);
  }

  onScrollToPageTokenChange() {
    this.updateActivePageMarker(true);
  }

  onShowPageMarkersChange() {
    this.updateActivePageMarker(false);
  }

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

  async getSourceCommit(): Promise<LunarSourceCommit | undefined> {
    return this.view ? getLunarEditorSourceCommit(this.view) : undefined;
  }

  async setHtml(value: string) {
    this.setEditorHtml(value || '');
  }

  async setSourceInput(value: string, sourceVersion: LunarSourceVersion) {
    this.setEditorHtml(
      value || '',
      sourceVersion.revision,
      sourceVersion.generation
    );
  }

  async getSourceState(): Promise<LunarSourceSnapshot | undefined> {
    return getLunarEditorSourceSnapshot(this.view);
  }

  async getSelectionFormattingState(): Promise<LunarSelectionFormattingState> {
    return this.view
      ? getLunarSelectionFormattingState(this.view.state)
      : EMPTY_LUNAR_SELECTION_FORMATTING_STATE;
  }

  async getHistoryState(): Promise<LunarHistoryState> {
    return this.readonly
      ? EMPTY_LUNAR_HISTORY_STATE
      : getLunarHistoryState(this.view?.state);
  }

  async getTableState(): Promise<TableState> {
    return getTableState(this.view);
  }

  async runTableCommand(command: TableCommand): Promise<boolean> {
    return !this.readonly && runTableCommand(this.view, command);
  }

  async undo(): Promise<boolean> {
    return this.runHistory('undo');
  }

  async redo(): Promise<boolean> {
    return this.runHistory('redo');
  }

  runHistory(action: 'undo' | 'redo') {
    if (!this.view || this.readonly) return false;
    const applied = runLunarHistoryCommand(this.view, action);
    if (applied) this.view.focus();
    return applied;
  }

  publishHistoryState() {
    this.historyStateChange.emit(
      this.readonly
        ? EMPTY_LUNAR_HISTORY_STATE
        : getLunarHistoryState(this.view?.state)
    );
  }

  async toggleInlineFormatting(
    tagName: LunarSelectionFormattingTagName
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

  async getAiContext(
    options: CreateAiEditorContextOptions = {}
  ): Promise<AiEditorContextResult> {
    return createAiEditorContext(this.view?.state, options);
  }

  async getAiRetrievalCatalog(): Promise<AiRetrievalCatalogResult> {
    return createAiRetrievalCatalog(this.view?.state);
  }

  async holdAiSelection(): Promise<boolean> {
    return this.view ? holdCoreAiSelection(this.view) : false;
  }

  async releaseAiSelection(): Promise<boolean> {
    return this.view ? releaseCoreAiSelection(this.view) : false;
  }

  async previewAiEditProposal(
    proposal: unknown,
    requestId: string
  ): Promise<CreateAiEditPreviewResult> {
    if (this.readonly) {
      return {
        kind: 'rejected',
        code: 'source-state-unavailable',
        message: '当前文档为只读。',
        requestId,
      };
    }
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

  async getAiEditPreview(): Promise<AiEditPreviewSnapshot> {
    return getAiEditPreviewSnapshot(this.view?.state);
  }

  async revealAiEditPreviewChange(operationId: string): Promise<boolean> {
    const targetElement = findAiEditPreviewChangeElement(
      this.view,
      operationId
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

  async acceptAiEditPreview(): Promise<AiEditPreviewActionResult> {
    if (this.readonly) {
      return {
        kind: 'rejected',
        code: 'source-state-unavailable',
        message: '当前文档为只读。',
      };
    }
    return this.view ? acceptCoreAiEditPreview(this.view) : { kind: 'missing' };
  }

  async revealAiEditNode(reference: AiEditNodeReference): Promise<boolean> {
    if (!this.view) return false;
    const position = findAiEditNodePosition(this.view.state.doc, reference);
    if (position === undefined) return false;
    expandLunarSectionsAt(this.view, position);
    const element = this.view.nodeDOM(position);
    if (!(element instanceof HTMLElement)) return false;
    element.scrollIntoView({
      behavior: 'smooth',
      block: 'center',
      inline: 'nearest',
    });
    this.highlightTarget(element);
    return true;
  }

  async rejectAiEditPreview(): Promise<AiEditPreviewActionResult> {
    return this.view ? discardAiEditPreview(this.view) : { kind: 'missing' };
  }

  async restoreLastSynchronizedSource() {
    if (this.readonly) return false;
    const sourceState = getLunarEditorSourceSnapshot(this.view);
    if (!sourceState) {
      return false;
    }
    this.setEditorHtml(
      sourceState.html,
      sourceState.sourceVersion.revision,
      sourceState.sourceVersion.generation
    );
    return true;
  }

  async countRemainingChangeTags() {
    return this.view?.dom.querySelectorAll('add, del').length || 0;
  }

  async focusFirstRemainingChange() {
    const change = this.view?.dom.querySelector<HTMLElement>('add, del');
    change?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    change?.classList.add('review-change--attention');
    if (change) {
      this.setDelay(
        () => change.classList.remove('review-change--attention'),
        1600
      );
    }
  }

  async revealTarget(target: RichEditorTarget) {
    if (typeof target === 'function') {
      const view = this.view;
      const matched = view && target(view.dom);
      if (!view || !matched) return false;
      if (matched instanceof Range) return this.revealCitationRange(view, matched);
      if (!view.dom.contains(matched)) return false;
      expandLunarSectionsAt(view, view.posAtDOM(matched, 0));
      const element = view.dom.contains(matched) ? matched : target(view.dom);
      if (!(element instanceof HTMLElement)) return false;
      element.scrollIntoView({ block: 'center', inline: 'nearest' });
      this.highlightTarget(element);
      return true;
    }
    const targetElement = findRichEditorTargetElement(this.view?.dom, target);
    const didReveal = scrollToRichEditorTarget(
      this.view?.dom,
      this.getEditorScrollContainer(),
      target
    );
    if (didReveal && targetElement) {
      this.highlightTarget(targetElement);
    }
    return didReveal;
  }

  private revealCitationRange(view: EditorView, range: Range) {
    if (!view.dom.contains(range.startContainer) || !view.dom.contains(range.endContainer)) return false;
    const from = view.posAtDOM(range.startContainer, range.startOffset);
    const to = view.posAtDOM(range.endContainer, range.endOffset);
    if (from < 0 || to <= from || to > view.state.doc.content.size) return false;

    if (this.targetHighlightTimer !== undefined) {
      this.clearDelay(this.targetHighlightTimer);
      this.targetHighlightTimer = undefined;
    }
    expandLunarSectionsAt(view, from);
    highlightLunarCitation(view, from, to);
    const highlighted = view.dom.querySelector<HTMLElement>(`[${citationHighlightAttribute}]`);
    highlighted?.scrollIntoView({ block: 'center', inline: 'nearest' });
    return Boolean(highlighted);
  }

  async revealActivePage() {
    this.updateActivePageMarker(true);
  }

  async getCurrentRevealTarget(): Promise<RichEditorNodeClickDetail> {
    if (!this.view) {
      return {};
    }

    const { from } = this.view.state.selection;
    const dom = this.view.domAtPos(from).node;
    const targetNode = dom instanceof HTMLElement ? dom : dom.parentElement;
    const targetId = findClosestElementId(targetNode, this.view.dom);
    const targetPath = getElementPathFromRoot(targetNode, this.view.dom);
    const targetText = this.getSelectionTargetText(from);

    return {
      targetId: targetId || undefined,
      targetPath: targetPath.length ? targetPath : undefined,
      targetText: targetText || undefined,
    };
  }

  async getScrollPosition() {
    const container = this.getEditorScrollContainer();
    return captureEditorScrollPosition(container, this.view?.dom);
  }

  async restoreScrollPosition(position: EditorScrollPosition) {
    restoreEditorScrollPosition(
      this.getEditorScrollContainer(),
      position,
      this.view?.dom
    );
  }

  getEditorScrollContainer() {
    return this.view?.dom;
  }

  highlightTarget(targetElement: HTMLElement) {
    if (!this.view || !highlightLunarTarget(this.view, targetElement)) {
      return;
    }
    if (this.targetHighlightTimer !== undefined) {
      this.clearDelay(this.targetHighlightTimer);
    }
    this.targetHighlightTimer = this.setDelay(() => {
      if (this.view) {
        clearLunarTargetHighlight(this.view);
      }
      this.targetHighlightTimer = undefined;
    }, 2000);
  }

  async isChanged() {
    return this.changed;
  }

  async markClean() {
    this.changed = false;
  }

  getInputSourceVersion(): LunarSourceVersion {
    return this.sourceVersion || { generation: 0, revision: 0 };
  }

  applySourceInput() {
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

  setEditorHtml(value: string, sourceRevision = 0, sourceGeneration = 0) {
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
    this.sourceStatusSignature = '';
    this.publishSourceStatus();
    this.publishSelectionFormattingState();
    this.publishHistoryState();
    this.updateActivePageMarker(false);
    this.scrollToUrlSelectionTarget();
  }

  publishSelectionFormattingState() {
    this.selectionFormattingChange.emit(
      this.view
        ? getLunarSelectionFormattingState(this.view.state)
        : EMPTY_LUNAR_SELECTION_FORMATTING_STATE
    );
  }

  publishSourceStatus(detail = getLunarEditorSourceStatus(this.view)) {
    if (!detail) {
      return;
    }
    const signature = JSON.stringify({
      status: detail.status,
      diagnostics: detail.diagnostics,
      // Synchronized content can change while its status stays synchronized.
      // Persistence subscribers need those accepted revisions, including Undo.
      sourceVersion: getLunarEditorSourceSnapshot(this.view)?.sourceVersion,
    });
    if (signature === this.sourceStatusSignature) {
      return;
    }
    this.sourceStatusSignature = signature;
    this.sourceStateChange.emit(detail);
  }

  updateActivePageMarker(shouldScroll: boolean) {
    if (!this.showPageMarkers) {
      this.view?.dom
        .querySelectorAll(
          '.html-page-section--active, .html-page-marker--active'
        )
        .forEach((node) => {
          node.classList.remove(
            'html-page-section--active',
            'html-page-marker--active'
          );
        });
      return;
    }
    updateActivePageMarker(
      this.view?.dom,
      this.activePageNumber,
      shouldScroll,
      this.getEditorScrollContainer()
    );
  }

  scrollToUrlSelectionTarget() {
    if (this.hasScrolledToSelectionTarget) {
      return;
    }
    const targetId = getSelectionTargetIdFromUrl();
    if (!targetId) {
      return;
    }
    this.requestFrame(() => {
      this.hasScrolledToSelectionTarget = scrollToSelectionTarget(
        this.view?.dom,
        this.getEditorScrollContainer(),
        targetId
      );
    });
  }

  getClickTargetText(event: MouseEvent) {
    const position = this.view?.posAtCoords({
      left: event.clientX,
      top: event.clientY,
    })?.pos;
    if (this.view && position !== undefined) {
      return this.getSelectionTargetText(position);
    }

    const element =
      event.target instanceof HTMLElement
        ? event.target
        : event.target instanceof Node
        ? event.target.parentElement
        : undefined;
    return (
      element?.textContent?.replace(/\s+/g, ' ').trim().slice(0, 160) || ''
    );
  }

  getSelectionTargetText(position: number) {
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
    const text = isInsideText
      ? `${textBefore}${textAfter}`
      : textAfter || textBefore;
    const offset = isInsideText
      ? textBefore.length
      : textAfter
      ? 0
      : textBefore.length;

    if (!text) {
      return '';
    }

    return text
      .slice(Math.max(0, offset - 48), Math.min(text.length, offset + 48))
      .replace(/\s+/g, ' ')
      .trim();
  }

  handleSelectionMenuAction(action: SelectionMenuAction) {
    if (!this.selectionToolbar.selectedText) {
      return;
    }
    const url =
      action === 'link' && this.selectionToolbar.targetId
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

  handleEditorClick(event: MouseEvent) {
    if (!this.view) {
      return;
    }

    const eventTarget = event.target as HTMLElement;
    const actionElement = eventTarget.closest<HTMLElement>(
      '[data-review-action]'
    );
    if (actionElement) {
      if (this.readonly) return;
      const target = resolveLunarReviewClickTarget(
        actionElement,
        this.view.state.doc
      );
      if (target) {
        event.preventDefault();
        event.stopPropagation();
        const changeElement =
          actionElement.closest<HTMLElement>('add, del') || actionElement;
        const pageNumber = findPageNumberForElement(
          this.view.dom,
          changeElement
        );
        if (applyLunarReviewAction(this.view, target)) {
          this.changed = true;
          this.requestFrame(() => {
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

    const targetId = findClosestElementId(
      event.target as Node | null,
      this.view.dom
    );
    const targetPath = getElementPathFromRoot(
      event.target as Node | null,
      this.view.dom
    );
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

  updateProps(
    next: Partial<
      Pick<
        LunarEditorController,
        | 'content'
        | 'sourceVersion'
        | 'readonly'
        | 'activePageNumber'
        | 'scrollToPageToken'
        | 'editorClass'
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
      Object.prototype.hasOwnProperty.call(next, 'sourceVersion') &&
      !Object.is(this.sourceVersion, next.sourceVersion)
    ) {
      this.sourceVersion = next.sourceVersion!;
      changed.add('sourceVersion');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'readonly') &&
      !Object.is(this.readonly, next.readonly)
    ) {
      this.readonly = next.readonly!;
      changed.add('readonly');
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
      Object.prototype.hasOwnProperty.call(next, 'editorClass') &&
      !Object.is(this.editorClass, next.editorClass)
    ) {
      this.editorClass = next.editorClass!;
      changed.add('editorClass');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'showPageMarkers') &&
      !Object.is(this.showPageMarkers, next.showPageMarkers)
    ) {
      this.showPageMarkers = next.showPageMarkers!;
      changed.add('showPageMarkers');
    }
    if (changed.has('content'))
      tasks.push(Promise.resolve(this.onContentChange()));
    if (changed.has('sourceVersion'))
      tasks.push(Promise.resolve(this.onSourceVersionChange()));
    if (changed.has('readonly'))
      tasks.push(Promise.resolve(this.onReadonlyChange()));
    if (changed.has('editorClass'))
      tasks.push(Promise.resolve(this.onEditorClassChange()));
    if (changed.has('activePageNumber'))
      tasks.push(Promise.resolve(this.onActivePageNumberChange()));
    if (changed.has('scrollToPageToken'))
      tasks.push(Promise.resolve(this.onScrollToPageTokenChange()));
    if (changed.has('showPageMarkers'))
      tasks.push(Promise.resolve(this.onShowPageMarkersChange()));
    if (changed.size) this.notifyView();
    return Promise.all(tasks).then(() => undefined);
  }
}
