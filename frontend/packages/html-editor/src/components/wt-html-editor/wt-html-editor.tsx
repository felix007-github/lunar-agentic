import {
  Component,
  Element,
  Event,
  EventEmitter,
  Method,
  Prop,
  State,
  Watch,
} from '@stencil/core';
import { HtmlEditorSession } from '../../utils/html-session';
import { EMPTY_LUNAR_HISTORY_STATE, type LunarHistoryState } from '../wt-lunar-editor/core/history';
import type {
  ReviewChangeResolvedDetail,
  RichEditorNodeClickDetail,
  SelectionMenuActionDetail,
  HtmlEditorMode,
  EditorScrollPosition,
  HtmlSourceCheckpointChangeDetail,
  HtmlSourceCheckpointDetail,
  HtmlSourceHistoryState,
  LunarSourceCommit,
  LunarSourceVersion,
} from '../../utils/types';
import {
  LunarSourceExportError,
  getLunarSourceExportErrorDetail,
  type LunarSourceExportErrorDetail,
  type LunarSourceSnapshot,
  type LunarSourceStatusDetail,
} from '../wt-lunar-editor/core/source';
import type {
  AiEditPreviewActionResult,
  AiEditNodeReference,
  AiEditPreviewSnapshot,
  AiEditorContextResult,
  AiRetrievalCatalogResult,
  CreateAiEditPreviewResult,
  CreateAiEditorContextOptions,
} from '../wt-lunar-editor/core/ai';
import {
  EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  type LunarSelectionFormattingState,
  type LunarSelectionFormattingTagName,
} from '../wt-lunar-editor/core/selection/selection-formatting';
import { formatter } from '../wt-code-editor/core/formatter';
import {
  type CodeEditorWithSelectionVersion,
  type CodeEditorWithSessionHistory,
  type PreviewWithScrollPosition,
  type RichEditorWithChangeState,
  type RichEditorWithScrollPosition,
  type RichEditorWithSelectionFormatting,
  type RichEditorWithHistory,
  type RichEditorWithSourceState,
} from './editor-element-capabilities';
import { HtmlEditorAiBridge } from './html-editor-ai-bridge';
import { renderHtmlEditorView } from './wt-html-editor.view';

@Component({
  tag: 'wt-html-editor',
  styleUrl: './wt-html-editor.scss',
  shadow: false,
})
export class WtHtmlEditor {
  @Element() hostEl!: HTMLElement;

  @Prop() content = '';
  @Prop() activePageNumber?: number;
  @Prop() scrollToPageToken?: number;
  @Prop() richEditorClass = 'html-editor__document';
  @Prop() showPageMarkers = false;
  @Prop() showSectionTags = true;
  @Prop() selectionMenuVisible = true;

  @Event() pageSectionClick!: EventEmitter<number>;
  @Event() reviewChangeResolved!: EventEmitter<ReviewChangeResolvedDetail>;
  @Event() selectionMenuAction!: EventEmitter<SelectionMenuActionDetail>;
  @Event() editorNodeClick!: EventEmitter<RichEditorNodeClickDetail>;
  @Event() sourceStateChange!: EventEmitter<LunarSourceStatusDetail>;
  @Event() sourceExportError!: EventEmitter<LunarSourceExportErrorDetail>;
  @Event()
  sourceCheckpointChange!: EventEmitter<HtmlSourceCheckpointChangeDetail>;
  @Event() aiEditPreviewChange!: EventEmitter<AiEditPreviewSnapshot>;
  @Event() historyStateChange!: EventEmitter<LunarHistoryState>;
  @Event() selectionFormattingChange!:
    EventEmitter<LunarSelectionFormattingState>;

  @State() editorMode: HtmlEditorMode = 'rich';
  @State() richEditorHtml = '';
  @State() richSourceVersion: LunarSourceVersion = {
    generation: 0,
    revision: 0,
  };
  @State() codeEditorHtml = '';
  @State() previewHtml = '';
  @State() codeEditorBusy = false;
  @State() codeEditorFormatting = false;
  @State() sourceIssue?: LunarSourceExportErrorDetail;

  private codeEditorEl?: HTMLWtCodeEditorElement;
  private previewEditorEl?: HTMLWtHtmlPreviewElement;
  private richEditorEl?: HTMLWtLunarEditorElement;
  private lastRichEditorTarget: RichEditorNodeClickDetail = {};
  private codeEntrySelectionVersion = 0;
  private pendingCodeRevealTarget: RichEditorNodeClickDetail = {};
  private pendingRichRevealTarget: RichEditorNodeClickDetail = {};
  private pendingRichScrollPosition?: EditorScrollPosition;
  private pendingPreviewScrollPosition?: EditorScrollPosition;
  private hasCodeSnapshot = false;
  private codeRenderVersion = 0;
  private sourceExportErrorSignature = '';
  private session = new HtmlEditorSession('');
  private aiBridge = new HtmlEditorAiBridge(
    () => this.editorMode,
    () => this.richEditorEl,
  );

  componentWillLoad() {
    this.resetContent(this.content);
  }

  @Watch('content')
  onContentChange(value: string) {
    this.resetContent(value || '');
  }

  @Watch('editorMode')
  async onEditorModeHistoryChange() {
    const mode = this.editorMode;
    const history = await this.getHistoryState();
    if (this.editorMode === mode) this.historyStateChange.emit(history);
  }

  @Method()
  async getHistoryState(): Promise<LunarHistoryState> {
    if (this.editorMode !== 'rich') return EMPTY_LUNAR_HISTORY_STATE;
    return (this.richEditorEl as RichEditorWithHistory | undefined)?.getHistoryState?.()
      ?? EMPTY_LUNAR_HISTORY_STATE;
  }

  @Method()
  async undo(): Promise<boolean> {
    if (this.editorMode !== 'rich') return false;
    return (this.richEditorEl as RichEditorWithHistory | undefined)?.undo?.() ?? false;
  }

  @Method()
  async redo(): Promise<boolean> {
    if (this.editorMode !== 'rich') return false;
    return (this.richEditorEl as RichEditorWithHistory | undefined)?.redo?.() ?? false;
  }

  @Method()
  async getHtml() {
    if (this.editorMode === 'raw') {
      const result = this.session.commitCodeEditorHtml(
        (await this.codeEditorEl?.getValue(false)) ?? this.codeEditorHtml,
      );
      await this.finalizeCodeCommit(result.checkpoint);
      return result.html;
    }

    try {
      return this.session.getCurrentHtmlFromRich(
        await this.getRichSourceCommit(),
      );
    } catch (error) {
      this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
      throw error;
    }
  }

  @Method()
  async getRemainingChangeCount() {
    if (this.editorMode === 'raw') {
      return this.session.countRemainingChangesFromCode(
        (await this.codeEditorEl?.getValue(false)) ?? this.codeEditorHtml,
      );
    }

    return this.richEditorEl?.countRemainingChangeTags() || 0;
  }

  @Method()
  async focusFirstRemainingChange() {
    if (this.editorMode === 'raw') {
      return;
    }

    await this.richEditorEl?.focusFirstRemainingChange();
  }

  @Method()
  async revealTarget(target: RichEditorNodeClickDetail) {
    if (this.editorMode === 'raw') {
      return this.codeEditorEl?.revealTarget(target) ?? false;
    }
    if (this.editorMode !== 'rich') {
      return false;
    }

    await this.richEditorEl?.componentOnReady?.();
    return this.richEditorEl?.revealTarget(target) ?? false;
  }

  @Method()
  async setEditorMode(mode: HtmlEditorMode) {
    await this.handleEditorModeChange(mode);
    return this.editorMode === mode;
  }

  @Method()
  async getSourceState(): Promise<LunarSourceSnapshot | undefined> {
    return (
      this.richEditorEl as RichEditorWithSourceState | undefined
    )?.getSourceState?.();
  }

  @Method()
  async getSelectionFormattingState(): Promise<LunarSelectionFormattingState> {
    if (this.editorMode !== 'rich') {
      return EMPTY_LUNAR_SELECTION_FORMATTING_STATE;
    }
    return (
      this.richEditorEl as RichEditorWithSelectionFormatting | undefined
    )?.getSelectionFormattingState?.() ??
      EMPTY_LUNAR_SELECTION_FORMATTING_STATE;
  }

  @Method()
  async toggleInlineFormatting(
    tagName: LunarSelectionFormattingTagName,
  ): Promise<boolean> {
    if (this.editorMode !== 'rich') {
      return false;
    }
    return (
      this.richEditorEl as RichEditorWithSelectionFormatting | undefined
    )?.toggleInlineFormatting?.(tagName) ?? false;
  }

  @Method()
  async getAiContext(
    options: CreateAiEditorContextOptions = {},
  ): Promise<AiEditorContextResult> {
    return this.aiBridge.getContext(options);
  }

  @Method()
  async getAiRetrievalCatalog(): Promise<AiRetrievalCatalogResult> {
    return this.aiBridge.getRetrievalCatalog();
  }

  @Method()
  async holdAiSelection(): Promise<boolean> {
    return this.aiBridge.holdSelection();
  }

  @Method()
  async releaseAiSelection(): Promise<boolean> {
    return this.aiBridge.releaseSelection();
  }

  @Method()
  async previewAiEditProposal(
    proposal: unknown,
    requestId: string,
  ): Promise<CreateAiEditPreviewResult> {
    return this.aiBridge.previewProposal(proposal, requestId);
  }

  @Method()
  async getAiEditPreview(): Promise<AiEditPreviewSnapshot> {
    return this.aiBridge.getPreview();
  }

  @Method()
  async revealAiEditPreviewChange(operationId: string): Promise<boolean> {
    return this.aiBridge.revealPreviewChange(operationId);
  }

  @Method()
  async revealAiEditNode(reference: AiEditNodeReference): Promise<boolean> {
    return this.aiBridge.revealNode(reference);
  }

  @Method()
  async acceptAiEditPreview(): Promise<AiEditPreviewActionResult> {
    return this.aiBridge.acceptPreview();
  }

  @Method()
  async rejectAiEditPreview(): Promise<AiEditPreviewActionResult> {
    return this.aiBridge.rejectPreview();
  }

  @Method()
  async getSourceHistoryState(): Promise<HtmlSourceHistoryState> {
    return this.session.getSourceHistoryState();
  }

  @Method()
  async undoSourceCheckpoint() {
    return this.applySourceCheckpoint('undo');
  }

  @Method()
  async redoSourceCheckpoint() {
    return this.applySourceCheckpoint('redo');
  }

  @Method()
  async restoreLastSynchronizedSource() {
    const richEditor = this.richEditorEl as
      | RichEditorWithSourceState
      | undefined;
    const sourceState = await richEditor?.getSourceState?.();
    if (
      !sourceState ||
      !(await richEditor?.restoreLastSynchronizedSource?.())
    ) {
      return false;
    }
    const recoveredDocument = this.session.getCurrentHtmlFromRich(
      await this.getRichSourceCommit(),
    );
    const state = this.session.reset(recoveredDocument);
    this.applySessionProjectionState(state);
    this.hasCodeSnapshot = false;
    this.clearSourceIssue();
    return true;
  }

  private resetContent(value: string) {
    const state = this.session.reset(value);
    this.applySessionProjectionState(state);
    this.hasCodeSnapshot = false;
    this.editorMode = 'rich';
    this.pendingPreviewScrollPosition = undefined;
    this.pendingRichScrollPosition = undefined;
    this.clearSourceIssue();
  }

  private applySessionProjectionState(
    state: ReturnType<HtmlEditorSession['getState']>,
  ) {
    this.richEditorHtml = state.editorHtml;
    this.richSourceVersion = state.richSourceVersion;
    this.codeEditorHtml = state.documentHtml;
    this.previewHtml = state.documentHtml;
  }

  private async getRichSourceCommit(): Promise<LunarSourceCommit> {
    const richEditor = this.richEditorEl as
      | RichEditorWithSourceState
      | undefined;
    const commit = await richEditor?.getSourceCommit();
    if (!commit) {
      throw new LunarSourceExportError(
        'source-state-unavailable',
        'The Rich editor source commit is not available.',
      );
    }
    return commit;
  }

  private async handleEditorModeChange(nextMode: HtmlEditorMode) {
    if (nextMode === this.editorMode) {
      return;
    }

    if (nextMode === 'preview') {
      this.pendingPreviewScrollPosition = this.editorMode === 'rich'
        ? await (
          this.richEditorEl as RichEditorWithScrollPosition | undefined
        )?.getScrollPosition?.()
        : undefined;
      try {
        if (this.editorMode === 'raw') {
          const rawHtml =
            (await this.codeEditorEl?.getValue(false)) ?? this.codeEditorHtml;
          const result = this.session.commitCodeEditorHtml(rawHtml);
          const sessionState = this.session.getState();
          this.applySessionProjectionState(sessionState);
          await (
            this.richEditorEl as RichEditorWithSourceState | undefined
          )?.setSourceInput(
            sessionState.editorHtml,
            sessionState.richSourceVersion,
          );
          await this.codeEditorEl?.markClean();
          await (
            this.codeEditorEl as CodeEditorWithSessionHistory | undefined
          )?.resetHistory?.();
          this.publishCreatedCheckpoint(result.checkpoint);
        } else {
          this.previewHtml = this.session.getCurrentHtmlFromRich(
            await this.getRichSourceCommit(),
          );
        }
        this.clearSourceIssue();
        this.editorMode = 'preview';
        await this.restorePendingPreviewScrollPosition();
      } catch (error) {
        this.pendingPreviewScrollPosition = undefined;
        this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
      }
      return;
    }

    if (this.editorMode === 'preview' && nextMode === 'rich') {
      this.pendingRichScrollPosition = await (
        this.previewEditorEl as PreviewWithScrollPosition | undefined
      )?.getScrollPosition?.();
      this.editorMode = 'rich';
      await this.richEditorEl?.componentOnReady?.();
      await this.waitForNextFrame();
      await this.restorePendingRichScrollPosition();
      return;
    }

    if (nextMode === 'raw') {
      this.pendingRichScrollPosition = await (
        this.richEditorEl as RichEditorWithScrollPosition | undefined
      )?.getScrollPosition?.();
      this.pendingCodeRevealTarget =
        (await (
          this.richEditorEl as RichEditorWithChangeState | undefined
        )?.getCurrentRevealTarget?.()) || this.lastRichEditorTarget;
      this.editorMode = 'raw';
      this.codeEditorBusy = true;
      await this.prepareCodeEditorSafely(++this.codeRenderVersion);
      return;
    }

    this.codeRenderVersion += 1;
    this.codeEditorBusy = false;
    const codeChanged = await this.codeEditorEl?.isChanged();
    if (!codeChanged) {
      const currentSelectionVersion =
        (await (
          this.codeEditorEl as CodeEditorWithSelectionVersion | undefined
        )?.getUserSelectionVersion?.()) || 0;
      this.editorMode = 'rich';

      if (currentSelectionVersion !== this.codeEntrySelectionVersion) {
        const currentCodeTarget =
          (await this.codeEditorEl?.getCurrentRevealTarget()) || {};
        this.pendingRichRevealTarget = currentCodeTarget;
        window.requestAnimationFrame(() => {
          void (async () => {
            await this.richEditorEl?.componentOnReady?.();
            await this.waitForNextFrame();
            const didRevealTarget = await this.richEditorEl?.revealTarget(
              this.pendingRichRevealTarget,
            );
            if (!didRevealTarget) {
              await this.restorePendingRichScrollPosition();
            } else {
              this.pendingRichScrollPosition = undefined;
            }
            this.pendingRichRevealTarget = {};
          })();
        });
        return;
      }

      window.requestAnimationFrame(() => {
        void (async () => {
          await this.waitForNextFrame();
          await this.restorePendingRichScrollPosition();
        })();
      });
      return;
    }

    this.pendingRichRevealTarget =
      (await this.codeEditorEl?.getCurrentRevealTarget()) || {};
    const rawHtml = await this.codeEditorEl?.getValue(false);
    const nextState = this.session.enterRichEditor(
      rawHtml ?? this.codeEditorHtml,
    );
    const sessionState = this.session.getState();
    this.applySessionProjectionState(sessionState);
    await (
      this.richEditorEl as RichEditorWithSourceState | undefined
    )?.setSourceInput(sessionState.editorHtml, sessionState.richSourceVersion);
    this.hasCodeSnapshot = true;
    await this.codeEditorEl?.markClean();
    await (
      this.codeEditorEl as CodeEditorWithSessionHistory | undefined
    )?.resetHistory?.();
    this.publishCreatedCheckpoint(nextState.checkpoint);
    this.clearSourceIssue();
    this.editorMode = 'rich';

    window.requestAnimationFrame(() => {
      void (async () => {
        await this.richEditorEl?.componentOnReady?.();
        await this.waitForNextFrame();
        const didRevealTarget = await this.richEditorEl?.revealTarget(
          this.pendingRichRevealTarget,
        );
        if (!didRevealTarget) {
          await this.richEditorEl?.revealActivePage();
        }
        this.pendingRichRevealTarget = {};
        this.pendingRichScrollPosition = undefined;
      })();
    });
  }

  private waitForNextFrame() {
    return new Promise<void>(resolve => {
      window.requestAnimationFrame(() => resolve());
    });
  }

  private async prepareCodeEditorSafely(renderVersion: number) {
    try {
      await this.prepareCodeEditor(renderVersion);
    } catch (error) {
      if (renderVersion !== this.codeRenderVersion) {
        return;
      }
      this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
      console.error(
        '[wt-html-editor] Failed to prepare Code mode from synchronized Rich source.',
        error,
      );
      this.editorMode = 'rich';
      this.codeEditorBusy = false;
      this.pendingCodeRevealTarget = {};
      await this.restorePendingRichScrollPosition();
    }
  }

  private async prepareCodeEditor(renderVersion: number) {
    await this.waitForNextFrame();

    const richSource = await this.getRichSourceCommit();
    const richChanged = await (
      this.richEditorEl as RichEditorWithChangeState | undefined
    )?.isChanged?.();

    if (richChanged) {
      const nextState = await this.session.enterCodeEditor(
        richSource,
        this.pendingCodeRevealTarget,
      );
      if (renderVersion !== this.codeRenderVersion) {
        return;
      }
      this.codeEditorHtml = nextState.content;
      this.hasCodeSnapshot = true;
      await (
        this.richEditorEl as RichEditorWithChangeState | undefined
      )?.markClean?.();
    } else {
      this.session.commitRichEditorSource(richSource);
    }
    if (!richChanged && !this.hasCodeSnapshot) {
      const nextState = this.session.enterCodeEditorFromSource(
        this.pendingCodeRevealTarget,
      );
      if (renderVersion !== this.codeRenderVersion) {
        return;
      }
      this.codeEditorHtml = nextState.content;
      this.hasCodeSnapshot = true;
    }

    await this.waitForNextFrame();
    if (renderVersion !== this.codeRenderVersion) {
      return;
    }

    await this.formatCodeEditorProjection();
    if (renderVersion !== this.codeRenderVersion) {
      return;
    }

    await this.codeEditorEl?.layout();
    await this.codeEditorEl?.revealTarget(this.pendingCodeRevealTarget);
    this.codeEntrySelectionVersion =
      (await (
        this.codeEditorEl as CodeEditorWithSelectionVersion | undefined
      )?.getUserSelectionVersion?.()) || 0;
    this.pendingCodeRevealTarget = {};
    this.codeEditorBusy = false;
  }

  private async restorePendingRichScrollPosition() {
    const scrollPosition = this.pendingRichScrollPosition;
    this.pendingRichScrollPosition = undefined;
    await (
      this.richEditorEl as RichEditorWithScrollPosition | undefined
    )?.restoreScrollPosition?.(scrollPosition || {});
  }

  private async restorePendingPreviewScrollPosition() {
    const scrollPosition = this.pendingPreviewScrollPosition;
    this.pendingPreviewScrollPosition = undefined;
    if (!scrollPosition) {
      return;
    }

    await this.waitForNextFrame();
    await this.previewEditorEl?.componentOnReady?.();
    await this.waitForNextFrame();
    await (
      this.previewEditorEl as PreviewWithScrollPosition | undefined
    )?.restoreScrollPosition?.(scrollPosition);
  }

  private async finalizeCodeCommit(checkpoint?: HtmlSourceCheckpointDetail) {
    if (!checkpoint) {
      return;
    }
    const state = this.session.getState();
    this.applySessionProjectionState(state);
    this.hasCodeSnapshot = true;
    await this.codeEditorEl?.markClean();
    await (
      this.codeEditorEl as CodeEditorWithSessionHistory | undefined
    )?.resetHistory?.();
    this.publishCreatedCheckpoint(checkpoint);
  }

  private publishCreatedCheckpoint(checkpoint?: HtmlSourceCheckpointDetail) {
    if (!checkpoint) {
      return;
    }
    this.sourceCheckpointChange.emit({
      action: 'create',
      checkpoint,
      history: this.session.getSourceHistoryState(),
    });
  }

  private async synchronizeCurrentModeForCheckpoint() {
    if (this.editorMode === 'raw') {
      return !(await this.codeEditorEl?.isChanged());
    }

    try {
      this.session.getCurrentHtmlFromRich(await this.getRichSourceCommit());
      return true;
    } catch (error) {
      this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
      return false;
    }
  }

  private async applySourceCheckpoint(action: 'undo' | 'redo') {
    if (!(await this.synchronizeCurrentModeForCheckpoint())) {
      return false;
    }
    const detail =
      action === 'undo'
        ? this.session.undoSourceCheckpoint()
        : this.session.redoSourceCheckpoint();
    if (!detail) {
      return false;
    }

    const state = this.session.getState();
    this.applySessionProjectionState(state);
    this.hasCodeSnapshot = true;
    this.clearSourceIssue();
    if (this.editorMode === 'raw') {
      await this.codeEditorEl?.setValue(state.documentHtml);
      await (
        this.codeEditorEl as CodeEditorWithSessionHistory | undefined
      )?.resetHistory?.();
    } else {
      const richEditor = this.richEditorEl as
        | RichEditorWithSourceState
        | undefined;
      await richEditor?.setSourceInput(
        state.editorHtml,
        state.richSourceVersion,
      );
    }
    this.sourceCheckpointChange.emit(detail);
    return true;
  }

  private handleSessionHistoryKeyDown(event: KeyboardEvent) {
    if (
      event.defaultPrevented ||
      event.altKey ||
      (!event.ctrlKey && !event.metaKey)
    ) {
      return;
    }
    const key = event.key.toLowerCase();
    const action =
      key === 'y' || (key === 'z' && event.shiftKey)
        ? 'redo'
        : key === 'z'
        ? 'undo'
        : undefined;
    if (!action) {
      return;
    }
    const history = this.session.getSourceHistoryState();
    if (action === 'undo' ? !history.canUndo : !history.canRedo) {
      return;
    }

    event.preventDefault();
    void this.applySourceCheckpoint(action);
  }

  private reportSourceExportError(detail: LunarSourceExportErrorDetail) {
    const signature = JSON.stringify(detail);
    this.sourceIssue = detail;
    if (signature === this.sourceExportErrorSignature) {
      return;
    }
    this.sourceExportErrorSignature = signature;
    this.sourceExportError.emit(detail);
  }

  private clearSourceIssue() {
    this.sourceIssue = undefined;
    this.sourceExportErrorSignature = '';
  }

  private handleSourceStateChange(event: CustomEvent<LunarSourceStatusDetail>) {
    event.stopPropagation();
    const detail = event.detail;
    if (detail.status === 'synchronized') {
      this.clearSourceIssue();
    } else {
      const diagnostic = detail.diagnostics[detail.diagnostics.length - 1];
      this.sourceIssue = {
        code: 'source-state-not-synchronized',
        message:
          diagnostic?.message || `Rich source state is ${detail.status}.`,
        status: detail.status,
        diagnostics: detail.diagnostics,
      };
    }
    this.sourceStateChange.emit(detail);
  }

  private handleSourceExportError(
    event: CustomEvent<LunarSourceExportErrorDetail>,
  ) {
    event.stopPropagation();
    this.reportSourceExportError(event.detail);
  }

  private async confirmSourceRestore() {
    const shouldRestore = window.confirm(
      'Restore the last synchronized HTML? Unsynchronized Rich changes will be discarded.',
    );
    if (shouldRestore) {
      await this.restoreLastSynchronizedSource();
    }
  }

  private handleEditorNodeClick(event: CustomEvent<RichEditorNodeClickDetail>) {
    event.stopPropagation();
    this.lastRichEditorTarget = event.detail;
    this.editorNodeClick.emit(event.detail);
  }

  private async formatCodeEditorProjection() {
    const codeEditor = this.codeEditorEl;
    if (!codeEditor) {
      return;
    }

    const currentHtml = await codeEditor.getValue(false);
    const formattedHtml = await formatter.formatXml(currentHtml);
    if (formattedHtml !== currentHtml) {
      await codeEditor.setValue(formattedHtml);
    }
    await (
      codeEditor as CodeEditorWithSessionHistory | undefined
    )?.resetHistory?.();
  }

  private async formatCodeEditor() {
    const codeEditor = this.codeEditorEl;
    if (!codeEditor || this.codeEditorFormatting) {
      return;
    }

    this.codeEditorFormatting = true;
    try {
      const revealTarget = await codeEditor.getCurrentRevealTarget();
      const currentHtml = await codeEditor.getValue(false);
      const formattedHtml = await formatter.formatXml(currentHtml);
      if (formattedHtml === currentHtml) {
        return;
      }

      await codeEditor.setValue(formattedHtml);
      const result = this.session.commitCodeEditorHtml(formattedHtml);
      await this.finalizeCodeCommit(result.checkpoint);
      await codeEditor.layout();
      await codeEditor.revealTarget(revealTarget);
    } finally {
      this.codeEditorFormatting = false;
    }
  }

  render() {
    return renderHtmlEditorView({
      editorMode: this.editorMode,
      showSectionTags: this.showSectionTags,
      selectionMenuVisible: this.selectionMenuVisible,
      sourceIssue: this.sourceIssue,
      richEditorHtml: this.richEditorHtml,
      richSourceVersion: this.richSourceVersion,
      codeEditorHtml: this.codeEditorHtml,
      previewHtml: this.previewHtml,
      activePageNumber: this.activePageNumber,
      scrollToPageToken: this.scrollToPageToken,
      richEditorClass: this.richEditorClass,
      showPageMarkers: this.showPageMarkers,
      codeEditorBusy: this.codeEditorBusy,
      codeEditorFormatting: this.codeEditorFormatting,
      setRichEditor: editor => {
        this.richEditorEl = editor;
      },
      setCodeEditor: editor => {
        this.codeEditorEl = editor;
      },
      setPreviewEditor: editor => {
        this.previewEditorEl = editor;
      },
      onHistoryKeyDown: event => this.handleSessionHistoryKeyDown(event),
      onHistoryStateChange: detail => this.historyStateChange.emit(
        this.editorMode === 'rich' ? detail : EMPTY_LUNAR_HISTORY_STATE,
      ),
      onRestoreSource: () => void this.confirmSourceRestore(),
      onFormatCode: () => void this.formatCodeEditor(),
      onPageSectionClick: pageNumber => this.pageSectionClick.emit(pageNumber),
      onReviewChangeResolved: detail =>
        this.reviewChangeResolved.emit(detail),
      onSelectionMenuAction: detail => this.selectionMenuAction.emit(detail),
      onEditorNodeClick: event => this.handleEditorNodeClick(event),
      onSourceStateChange: event => this.handleSourceStateChange(event),
      onSourceExportError: event => this.handleSourceExportError(event),
      onAiEditPreviewChange: detail => this.aiEditPreviewChange.emit(detail),
      onSelectionFormattingChange: detail =>
        this.selectionFormattingChange.emit(detail),
    });
  }
}
