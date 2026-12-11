import type {
  AiEditNodeReference,
  AiEditPreviewActionResult,
  AiEditPreviewSnapshot,
  AiEditorContextResult,
  AiRetrievalCatalogResult,
  CreateAiEditPreviewResult,
  CreateAiEditorContextOptions,
} from '../../plugins/ai/index';
import { formatter } from '@mache-hangar/lunar-editor-core/code/formatter';
import { EMPTY_TABLE_STATE, type TableCommand, type TableState } from '@mache-hangar/lunar-editor-react/extensions/table';
import {
  EMPTY_LUNAR_HISTORY_STATE,
  type LunarHistoryState,
} from '@mache-hangar/lunar-editor-core/history';
import {
  EMPTY_LUNAR_SELECTION_FORMATTING_STATE,
  type LunarSelectionFormattingState,
  type LunarSelectionFormattingTagName,
} from '@mache-hangar/lunar-editor-core/selection/selection-formatting';
import {
  LunarSourceExportError,
  getLunarSourceExportErrorDetail,
  type LunarSourceExportErrorDetail,
  type LunarSourceSnapshot,
  type LunarSourceStatusDetail,
} from '../source/index';
import { HtmlEditorSession } from '../utils/html-session';
import { sanitizeHtml } from '../utils/html-handler';
import type {
  EditorScrollPosition,
  HtmlEditorMode,
  HtmlSourceCheckpointChangeDetail,
  HtmlSourceCheckpointDetail,
  HtmlSourceHistoryState,
  LunarSourceCommit,
  LunarSourceVersion,
  ReviewChangeResolvedDetail,
  RichEditorNodeClickDetail,
  RichEditorTarget,
  SelectionMenuActionDetail,
} from '../utils/types';
import {
  ControllerEvent,
  EditorController,
} from '@mache-hangar/lunar-editor-core/controllers/controller';
import type {
  CodeEditorPort,
  PreviewEditorPort,
  RichEditorPort,
} from './editor-ports';
import {
  type CodeEditorWithSelectionVersion,
  type CodeEditorWithSessionHistory,
  type PreviewWithScrollPosition,
  type RichEditorWithChangeState,
  type RichEditorWithHistory,
  type RichEditorWithScrollPosition,
  type RichEditorWithSelectionFormatting,
  type RichEditorWithSourceState,
} from './editor-ports';
import { HtmlEditorAiBridge } from './html-editor-ai-bridge';

export class HtmlEditorController extends EditorController {
  private contentEpoch = 0;
  hostEl!: HTMLElement;

  content = '';

  readOnly = false;

  activePageNumber?: number;

  scrollToPageToken?: number;

  richEditorClass = 'html-editor__document';

  showPageMarkers = false;

  showSectionTags = true;

  selectionMenuVisible = true;

  pageSectionClick = new ControllerEvent<number>();

  reviewChangeResolved = new ControllerEvent<ReviewChangeResolvedDetail>();

  selectionMenuAction = new ControllerEvent<SelectionMenuActionDetail>();

  editorNodeClick = new ControllerEvent<RichEditorNodeClickDetail>();

  sourceStateChange = new ControllerEvent<LunarSourceStatusDetail>(true);

  contentSnapshotChange = new ControllerEvent<string>();

  private snapshotRequest = 0;
  private publishedSnapshot?: string;

  sourceExportError = new ControllerEvent<LunarSourceExportErrorDetail>();

  sourceCheckpointChange =
    new ControllerEvent<HtmlSourceCheckpointChangeDetail>();

  aiEditPreviewChange = new ControllerEvent<AiEditPreviewSnapshot>(true);

  historyStateChange = new ControllerEvent<LunarHistoryState>(true);
  tableStateChange = new ControllerEvent<TableState>(true);

  selectionFormattingChange =
    new ControllerEvent<LunarSelectionFormattingState>(true);

  private _editorMode: HtmlEditorMode = 'rich';
  get editorMode() {
    return this._editorMode;
  }
  set editorMode(value: HtmlEditorMode) {
    if (Object.is(this._editorMode, value)) return;
    this._editorMode = value;
    this.notifyView();
    void this.onEditorModeHistoryChange();
  }

  private _richEditorHtml = '';
  get richEditorHtml() {
    return this._richEditorHtml;
  }
  set richEditorHtml(value: typeof this._richEditorHtml) {
    if (Object.is(this._richEditorHtml, value)) return;
    this._richEditorHtml = value;
    this.notifyView();
  }

  private _richSourceVersion: LunarSourceVersion = {
    generation: 0,
    revision: 0,
  };
  get richSourceVersion() {
    return this._richSourceVersion;
  }
  set richSourceVersion(value: LunarSourceVersion) {
    if (Object.is(this._richSourceVersion, value)) return;
    this._richSourceVersion = value;
    this.notifyView();
  }

  private _codeEditorHtml = '';
  get codeEditorHtml() {
    return this._codeEditorHtml;
  }
  set codeEditorHtml(value: typeof this._codeEditorHtml) {
    if (Object.is(this._codeEditorHtml, value)) return;
    this._codeEditorHtml = value;
    this.notifyView();
  }

  private _previewHtml = '';
  get previewHtml() {
    return this._previewHtml;
  }
  set previewHtml(value: typeof this._previewHtml) {
    if (Object.is(this._previewHtml, value)) return;
    this._previewHtml = value;
    this.notifyView();
  }

  private _codeEditorBusy = false;
  get codeEditorBusy() {
    return this._codeEditorBusy;
  }
  set codeEditorBusy(value: typeof this._codeEditorBusy) {
    if (Object.is(this._codeEditorBusy, value)) return;
    this._codeEditorBusy = value;
    this.notifyView();
  }

  private _codeEditorFormatting = false;
  get codeEditorFormatting() {
    return this._codeEditorFormatting;
  }
  set codeEditorFormatting(value: typeof this._codeEditorFormatting) {
    if (Object.is(this._codeEditorFormatting, value)) return;
    this._codeEditorFormatting = value;
    this.notifyView();
  }

  private _sourceIssue: LunarSourceExportErrorDetail | undefined;
  get sourceIssue() {
    return this._sourceIssue;
  }
  set sourceIssue(value: LunarSourceExportErrorDetail | undefined) {
    if (Object.is(this._sourceIssue, value)) return;
    this._sourceIssue = value;
    this.notifyView();
  }

  codeEditorEl?: CodeEditorPort;

  previewEditorEl?: PreviewEditorPort;

  richEditorEl?: RichEditorPort;

  lastRichEditorTarget: RichEditorNodeClickDetail = {};

  codeEntrySelectionVersion = 0;

  pendingCodeRevealTarget: RichEditorNodeClickDetail = {};

  pendingRichRevealTarget: RichEditorNodeClickDetail = {};

  pendingRichScrollPosition?: EditorScrollPosition;

  pendingPreviewScrollPosition?: EditorScrollPosition;

  hasCodeSnapshot = false;

  codeRenderVersion = 0;

  sourceExportErrorSignature = '';

  session = new HtmlEditorSession('');

  aiBridge = new HtmlEditorAiBridge(
    () => this.editorMode,
    () => this.richEditorEl
  );

  initialize() {
    this.resetContent(this.content);
  }

  onContentChange(value: string) {
    this.resetContent(value || '');
  }

  async onEditorModeHistoryChange() {
    const mode = this.editorMode;
    const history = await this.getHistoryState();
    if (this.editorMode === mode) this.historyStateChange.emit(history);
    const table = await this.getTableState();
    if (this.editorMode === mode) this.tableStateChange.emit(table);
  }

  async getHistoryState(): Promise<LunarHistoryState> {
    if (this.readOnly || this.editorMode !== 'rich') return EMPTY_LUNAR_HISTORY_STATE;
    return (
      (
        this.richEditorEl as RichEditorWithHistory | undefined
      )?.getHistoryState?.() ?? EMPTY_LUNAR_HISTORY_STATE
    );
  }

  async getTableState(): Promise<TableState> {
    return !this.readOnly && this.editorMode === 'rich'
      ? this.richEditorEl?.getTableState?.() ?? EMPTY_TABLE_STATE
      : EMPTY_TABLE_STATE;
  }

  async runTableCommand(command: TableCommand): Promise<boolean> {
    return !this.readOnly && this.editorMode === 'rich'
      ? this.richEditorEl?.runTableCommand?.(command) ?? false
      : false;
  }

  async undo(): Promise<boolean> {
    if (this.readOnly || this.editorMode !== 'rich') return false;
    return (
      (this.richEditorEl as RichEditorWithHistory | undefined)?.undo?.() ??
      false
    );
  }

  async redo(): Promise<boolean> {
    if (this.readOnly || this.editorMode !== 'rich') return false;
    return (
      (this.richEditorEl as RichEditorWithHistory | undefined)?.redo?.() ??
      false
    );
  }

  async getHtml(): Promise<string> {
    if (this.readOnly) return this.getHtmlSnapshot();
    const epoch = this.contentEpoch;
    if (this.editorMode === 'raw') {
      const html =
        (await this.codeEditorEl?.getValue(false)) ?? this.codeEditorHtml;
      if (epoch !== this.contentEpoch) return this.getHtml();
      if (this.readOnly) return this.getHtmlSnapshot();
      const result = this.session.commitCodeEditorHtml(html);
      await this.finalizeCodeCommit(result.checkpoint);
      if (epoch !== this.contentEpoch) return this.getHtml();
      return result.html;
    }

    try {
      const commit = await this.getRichSourceCommit();
      if (epoch !== this.contentEpoch) return this.getHtml();
      return this.session.getCurrentHtmlFromRich(commit);
    } catch (error) {
      if (epoch !== this.contentEpoch) return this.getHtml();
      this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
      throw error;
    }
  }

  /** Read accepted source without committing a raw checkpoint or resetting undo. */
  async getHtmlSnapshot(): Promise<string> {
    const epoch = this.contentEpoch;
    const mode = this.editorMode;
    if (mode === 'raw') {
      const changed = await this.codeEditorEl?.isChanged();
      const html = changed
        ? sanitizeHtml(await this.codeEditorEl!.getValue(false))
        : this.session.getState().documentHtml;
      return epoch === this.contentEpoch && mode === this.editorMode
        ? html
        : this.getHtmlSnapshot();
    }
    const commit = await this.getRichSourceCommit();
    if (epoch !== this.contentEpoch || mode !== this.editorMode) {
      return this.getHtmlSnapshot();
    }
    return this.session.getCurrentHtmlFromRich(commit);
  }

  async publishContentSnapshot() {
    const request = ++this.snapshotRequest;
    const epoch = this.contentEpoch;
    try {
      const html = await this.getHtmlSnapshot();
      if (request !== this.snapshotRequest || epoch !== this.contentEpoch) return;
      if (html === this.publishedSnapshot) return;
      this.publishedSnapshot = html;
      this.contentSnapshotChange.emit(html);
    } catch (error) {
      if (request !== this.snapshotRequest || epoch !== this.contentEpoch) return;
      this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
    }
  }

  async getRemainingChangeCount() {
    if (this.editorMode === 'raw') {
      return this.session.countRemainingChangesFromCode(
        (await this.codeEditorEl?.getValue(false)) ?? this.codeEditorHtml
      );
    }

    return this.richEditorEl?.countRemainingChangeTags() || 0;
  }

  async focusFirstRemainingChange() {
    if (this.editorMode === 'raw') {
      return;
    }

    await this.richEditorEl?.focusFirstRemainingChange();
  }

  async revealTarget(target: RichEditorTarget) {
    if (this.editorMode === 'raw') {
      if (typeof target === 'function') return false;
      return this.codeEditorEl?.revealTarget(target) ?? false;
    }
    if (this.editorMode !== 'rich') {
      return false;
    }

    await this.richEditorEl?.whenReady?.();
    return this.richEditorEl?.revealTarget(target) ?? false;
  }

  async setEditorMode(mode: HtmlEditorMode) {
    await this.handleEditorModeChange(mode);
    return this.editorMode === mode;
  }

  async getSourceState(): Promise<LunarSourceSnapshot | undefined> {
    return (
      this.richEditorEl as RichEditorWithSourceState | undefined
    )?.getSourceState?.();
  }

  async getSelectionFormattingState(): Promise<LunarSelectionFormattingState> {
    if (this.editorMode !== 'rich') {
      return EMPTY_LUNAR_SELECTION_FORMATTING_STATE;
    }
    return (
      (
        this.richEditorEl as RichEditorWithSelectionFormatting | undefined
      )?.getSelectionFormattingState?.() ??
      EMPTY_LUNAR_SELECTION_FORMATTING_STATE
    );
  }

  async toggleInlineFormatting(
    tagName: LunarSelectionFormattingTagName
  ): Promise<boolean> {
    if (this.readOnly || this.editorMode !== 'rich') {
      return false;
    }
    return (
      (
        this.richEditorEl as RichEditorWithSelectionFormatting | undefined
      )?.toggleInlineFormatting?.(tagName) ?? false
    );
  }

  async getAiContext(
    options: CreateAiEditorContextOptions = {}
  ): Promise<AiEditorContextResult> {
    return this.aiBridge.getContext(options);
  }

  async getAiRetrievalCatalog(): Promise<AiRetrievalCatalogResult> {
    return this.aiBridge.getRetrievalCatalog();
  }

  async holdAiSelection(): Promise<boolean> {
    return this.aiBridge.holdSelection();
  }

  async releaseAiSelection(): Promise<boolean> {
    return this.aiBridge.releaseSelection();
  }

  async previewAiEditProposal(
    proposal: unknown,
    requestId: string
  ): Promise<CreateAiEditPreviewResult> {
    if (this.readOnly) {
      return {
        kind: 'rejected',
        code: 'source-state-unavailable',
        message: '当前文档为只读。',
        requestId,
      };
    }
    return this.aiBridge.previewProposal(proposal, requestId);
  }

  async getAiEditPreview(): Promise<AiEditPreviewSnapshot> {
    return this.aiBridge.getPreview();
  }

  async revealAiEditPreviewChange(operationId: string): Promise<boolean> {
    return this.aiBridge.revealPreviewChange(operationId);
  }

  async revealAiEditNode(reference: AiEditNodeReference): Promise<boolean> {
    return this.aiBridge.revealNode(reference);
  }

  async acceptAiEditPreview(): Promise<AiEditPreviewActionResult> {
    if (this.readOnly) {
      return {
        kind: 'rejected',
        code: 'source-state-unavailable',
        message: '当前文档为只读。',
      };
    }
    return this.aiBridge.acceptPreview();
  }

  async rejectAiEditPreview(): Promise<AiEditPreviewActionResult> {
    return this.aiBridge.rejectPreview();
  }

  async getSourceHistoryState(): Promise<HtmlSourceHistoryState> {
    return this.session.getSourceHistoryState();
  }

  async undoSourceCheckpoint() {
    return this.applySourceCheckpoint('undo');
  }

  async redoSourceCheckpoint() {
    return this.applySourceCheckpoint('redo');
  }

  async restoreLastSynchronizedSource() {
    if (this.readOnly) return false;
    const richEditor = this.richEditorEl as
      | RichEditorWithSourceState
      | undefined;
    const sourceState = await richEditor?.getSourceState?.();
    if (
      this.readOnly || !sourceState ||
      !(await richEditor?.restoreLastSynchronizedSource?.())
    ) {
      return false;
    }
    const recoveredDocument = this.session.getCurrentHtmlFromRich(
      await this.getRichSourceCommit()
    );
    const state = this.session.reset(recoveredDocument);
    this.applySessionProjectionState(state);
    this.hasCodeSnapshot = false;
    this.clearSourceIssue();
    return true;
  }

  resetContent(value: string) {
    this.contentEpoch++;
    this.snapshotRequest++;
    this.publishedSnapshot = undefined;
    this.codeRenderVersion++;
    super.dispose();
    this.pendingCodeRevealTarget = {};
    this.pendingRichRevealTarget = {};
    const state = this.session.reset(value);
    this.applySessionProjectionState(state);
    this.hasCodeSnapshot = false;
    this.codeEditorBusy = false;
    this.codeEditorFormatting = false;
    this.editorMode = 'rich';
    this.pendingPreviewScrollPosition = undefined;
    this.pendingRichScrollPosition = undefined;
    this.clearSourceIssue();
  }

  applySessionProjectionState(
    state: ReturnType<HtmlEditorSession['getState']>
  ) {
    this.richEditorHtml = state.editorHtml;
    this.richSourceVersion = state.richSourceVersion;
    this.codeEditorHtml = state.documentHtml;
    this.previewHtml = state.documentHtml;
  }

  async getRichSourceCommit(): Promise<LunarSourceCommit> {
    const richEditor = this.richEditorEl as
      | RichEditorWithSourceState
      | undefined;
    const commit = await richEditor?.getSourceCommit();
    if (!commit) {
      throw new LunarSourceExportError(
        'source-state-unavailable',
        'The Rich editor source commit is not available.'
      );
    }
    return commit;
  }

  async handleEditorModeChange(nextMode: HtmlEditorMode) {
    const epoch = this.contentEpoch;
    const isCurrent = () => epoch === this.contentEpoch;
    if (nextMode === this.editorMode) {
      return;
    }

    if (nextMode === 'preview') {
      this.pendingPreviewScrollPosition =
        this.editorMode === 'rich'
          ? await (
              this.richEditorEl as RichEditorWithScrollPosition | undefined
            )?.getScrollPosition?.()
          : undefined;
      if (!isCurrent()) return;
      try {
        if (this.editorMode === 'raw') {
          // A formatted display projection is not an edit. Keep the accepted
          // source when a read-only viewer switches from Raw to Preview.
          const usesAcceptedSource = this.readOnly && !(await this.codeEditorEl?.isChanged());
          const rawHtml = usesAcceptedSource
            ? this.session.getState().documentHtml
            : (await this.codeEditorEl?.getValue(false)) ?? this.codeEditorHtml;
          if (!isCurrent()) return;
          const result = this.session.commitCodeEditorHtml(rawHtml);
          const sessionState = this.session.getState();
          this.applySessionProjectionState(sessionState);
          await (
            this.richEditorEl as RichEditorWithSourceState | undefined
          )?.setSourceInput(
            sessionState.editorHtml,
            sessionState.richSourceVersion
          );
          if (!isCurrent()) return;
          await this.codeEditorEl?.markClean();
          await (
            this.codeEditorEl as CodeEditorWithSessionHistory | undefined
          )?.resetHistory?.();
          this.publishCreatedCheckpoint(result.checkpoint);
        } else {
          const commit = await this.getRichSourceCommit();
          if (!isCurrent()) return;
          this.previewHtml = this.session.getCurrentHtmlFromRich(commit);
        }
        if (!isCurrent()) return;
        this.clearSourceIssue();
        this.editorMode = 'preview';
        await this.restorePendingPreviewScrollPosition();
      } catch (error) {
        if (!isCurrent()) return;
        this.pendingPreviewScrollPosition = undefined;
        this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
      }
      return;
    }

    if (this.editorMode === 'preview' && nextMode === 'rich') {
      this.pendingRichScrollPosition = await (
        this.previewEditorEl as PreviewWithScrollPosition | undefined
      )?.getScrollPosition?.();
      if (!isCurrent()) return;
      this.editorMode = 'rich';
      await this.richEditorEl?.whenReady?.();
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
      if (!isCurrent()) return;
      this.editorMode = 'raw';
      this.codeEditorBusy = true;
      await this.prepareCodeEditorSafely(++this.codeRenderVersion);
      return;
    }

    this.codeRenderVersion += 1;
    this.codeEditorBusy = false;
    const codeChanged = await this.codeEditorEl?.isChanged();
    if (!isCurrent()) return;
    if (!codeChanged) {
      const currentSelectionVersion =
        (await (
          this.codeEditorEl as CodeEditorWithSelectionVersion | undefined
        )?.getUserSelectionVersion?.()) || 0;
      if (!isCurrent()) return;
      this.editorMode = 'rich';

      if (currentSelectionVersion !== this.codeEntrySelectionVersion) {
        const currentCodeTarget =
          (await this.codeEditorEl?.getCurrentRevealTarget()) || {};
        this.pendingRichRevealTarget = currentCodeTarget;
        this.requestFrame(() => {
          void (async () => {
            await this.richEditorEl?.whenReady?.();
            await this.waitForNextFrame();
            if (!isCurrent()) return;
            const didRevealTarget = await this.richEditorEl?.revealTarget(
              this.pendingRichRevealTarget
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

      this.requestFrame(() => {
        void (async () => {
          await this.waitForNextFrame();
          if (!isCurrent()) return;
          await this.restorePendingRichScrollPosition();
        })();
      });
      return;
    }

    this.pendingRichRevealTarget =
      (await this.codeEditorEl?.getCurrentRevealTarget()) || {};
    const rawHtml = await this.codeEditorEl?.getValue(false);
    if (!isCurrent()) return;
    const nextState = this.session.enterRichEditor(
      rawHtml ?? this.codeEditorHtml
    );
    const sessionState = this.session.getState();
    this.applySessionProjectionState(sessionState);
    await (
      this.richEditorEl as RichEditorWithSourceState | undefined
    )?.setSourceInput(sessionState.editorHtml, sessionState.richSourceVersion);
    if (!isCurrent()) return;
    this.hasCodeSnapshot = true;
    await this.codeEditorEl?.markClean();
    await (
      this.codeEditorEl as CodeEditorWithSessionHistory | undefined
    )?.resetHistory?.();
    this.publishCreatedCheckpoint(nextState.checkpoint);
    this.clearSourceIssue();
    this.editorMode = 'rich';

    this.requestFrame(() => {
      void (async () => {
        await this.richEditorEl?.whenReady?.();
        await this.waitForNextFrame();
        if (!isCurrent()) return;
        const didRevealTarget = await this.richEditorEl?.revealTarget(
          this.pendingRichRevealTarget
        );
        if (!didRevealTarget) {
          await this.richEditorEl?.revealActivePage();
        }
        this.pendingRichRevealTarget = {};
        this.pendingRichScrollPosition = undefined;
      })();
    });
  }

  waitForNextFrame() {
    return this.nextFrame();
  }

  async prepareCodeEditorSafely(renderVersion: number) {
    try {
      await this.prepareCodeEditor(renderVersion);
    } catch (error) {
      if (renderVersion !== this.codeRenderVersion) {
        return;
      }
      this.reportSourceExportError(getLunarSourceExportErrorDetail(error));
      console.error(
        '[HtmlEditorController] Failed to prepare Code mode from synchronized Rich source.',
        error
      );
      this.editorMode = 'rich';
      this.codeEditorBusy = false;
      this.pendingCodeRevealTarget = {};
      await this.restorePendingRichScrollPosition();
    }
  }

  async prepareCodeEditor(renderVersion: number) {
    await this.waitForNextFrame();
    if (renderVersion !== this.codeRenderVersion) return;

    const richSource = await this.getRichSourceCommit();
    const richChanged = await (
      this.richEditorEl as RichEditorWithChangeState | undefined
    )?.isChanged?.();
    if (renderVersion !== this.codeRenderVersion) return;

    if (richChanged) {
      const nextState = await this.session.enterCodeEditor(
        richSource,
        this.pendingCodeRevealTarget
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
        this.pendingCodeRevealTarget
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

  async restorePendingRichScrollPosition() {
    const scrollPosition = this.pendingRichScrollPosition;
    this.pendingRichScrollPosition = undefined;
    await (
      this.richEditorEl as RichEditorWithScrollPosition | undefined
    )?.restoreScrollPosition?.(scrollPosition || {});
  }

  async restorePendingPreviewScrollPosition() {
    const scrollPosition = this.pendingPreviewScrollPosition;
    this.pendingPreviewScrollPosition = undefined;
    if (!scrollPosition) {
      return;
    }

    await this.waitForNextFrame();
    await this.previewEditorEl?.whenReady?.();
    await this.waitForNextFrame();
    await (
      this.previewEditorEl as PreviewWithScrollPosition | undefined
    )?.restoreScrollPosition?.(scrollPosition);
  }

  async finalizeCodeCommit(checkpoint?: HtmlSourceCheckpointDetail) {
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

  publishCreatedCheckpoint(checkpoint?: HtmlSourceCheckpointDetail) {
    if (!checkpoint) {
      return;
    }
    this.sourceCheckpointChange.emit({
      action: 'create',
      checkpoint,
      history: this.session.getSourceHistoryState(),
    });
  }

  async synchronizeCurrentModeForCheckpoint() {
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

  async applySourceCheckpoint(action: 'undo' | 'redo') {
    if (this.readOnly) return false;
    if (!(await this.synchronizeCurrentModeForCheckpoint())) {
      return false;
    }
    if (this.readOnly) return false;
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
        state.richSourceVersion
      );
    }
    this.sourceCheckpointChange.emit(detail);
    return true;
  }

  handleSessionHistoryKeyDown(event: KeyboardEvent) {
    if (
      this.readOnly || event.defaultPrevented ||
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

  reportSourceExportError(detail: LunarSourceExportErrorDetail) {
    // A recovered synchronization must notify consumers even if Undo returns
    // exactly to the last published HTML, so unsaved/export guards can clear.
    this.publishedSnapshot = undefined;
    const signature = JSON.stringify(detail);
    this.sourceIssue = detail;
    if (signature === this.sourceExportErrorSignature) {
      return;
    }
    this.sourceExportErrorSignature = signature;
    this.sourceExportError.emit(detail);
  }

  clearSourceIssue() {
    this.sourceIssue = undefined;
    this.sourceExportErrorSignature = '';
  }

  handleSourceStateChange(detail: LunarSourceStatusDetail) {
    if (detail.status === 'synchronized') {
      this.clearSourceIssue();
    } else {
      this.publishedSnapshot = undefined;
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
    if (detail.status === 'synchronized' && this.editorMode !== 'raw' && this.richEditorEl) {
      void this.publishContentSnapshot();
    }
  }

  handleSourceExportError(detail: LunarSourceExportErrorDetail) {
    this.reportSourceExportError(detail);
  }

  async confirmSourceRestore() {
    if (this.readOnly) return;
    const shouldRestore = window.confirm(
      'Restore the last synchronized HTML? Unsynchronized Rich changes will be discarded.'
    );
    if (shouldRestore) {
      await this.restoreLastSynchronizedSource();
    }
  }

  handleEditorNodeClick(detail: RichEditorNodeClickDetail) {
    this.lastRichEditorTarget = detail;
    this.editorNodeClick.emit(detail);
  }

  async formatCodeEditorProjection() {
    const codeEditor = this.codeEditorEl;
    const renderVersion = this.codeRenderVersion;
    if (!codeEditor) {
      return;
    }

    const currentHtml = await codeEditor.getValue(false);
    if (renderVersion !== this.codeRenderVersion) return;
    const formattedHtml = await formatter.formatXml(currentHtml);
    if (renderVersion !== this.codeRenderVersion) return;
    if (formattedHtml !== currentHtml) {
      await codeEditor.setValue(formattedHtml);
    }
    await (
      codeEditor as CodeEditorWithSessionHistory | undefined
    )?.resetHistory?.();
    // Formatting this display projection is not a user edit. Otherwise merely
    // visiting Raw mode commits a new source document and clears Rich undo.
    await codeEditor.markClean?.();
  }

  async formatCodeEditor() {
    const codeEditor = this.codeEditorEl;
    const renderVersion = this.codeRenderVersion;
    if (this.readOnly || !codeEditor || this.codeEditorBusy || this.codeEditorFormatting) {
      return;
    }

    this.codeEditorFormatting = true;
    try {
      const revealTarget = await codeEditor.getCurrentRevealTarget();
      const currentHtml = await codeEditor.getValue(false);
      const formattedHtml = await formatter.formatXml(currentHtml);
      if (this.readOnly || renderVersion !== this.codeRenderVersion) return;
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

  dispose() {
    this.contentEpoch++;
    this.codeRenderVersion++;
    super.dispose();
  }
  updateProps(
    next: Partial<
      Pick<
        HtmlEditorController,
        | 'content'
        | 'readOnly'
        | 'activePageNumber'
        | 'scrollToPageToken'
        | 'richEditorClass'
        | 'showPageMarkers'
        | 'showSectionTags'
        | 'selectionMenuVisible'
      >
    >
  ) {
    const tasks: Promise<unknown>[] = [];
    const changed = new Set<string>();
    if (next.readOnly !== undefined && this.readOnly !== next.readOnly) {
      this.readOnly = next.readOnly;
      changed.add('readOnly');
    }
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
      Object.prototype.hasOwnProperty.call(next, 'richEditorClass') &&
      !Object.is(this.richEditorClass, next.richEditorClass)
    ) {
      this.richEditorClass = next.richEditorClass!;
      changed.add('richEditorClass');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'showPageMarkers') &&
      !Object.is(this.showPageMarkers, next.showPageMarkers)
    ) {
      this.showPageMarkers = next.showPageMarkers!;
      changed.add('showPageMarkers');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'showSectionTags') &&
      !Object.is(this.showSectionTags, next.showSectionTags)
    ) {
      this.showSectionTags = next.showSectionTags!;
      changed.add('showSectionTags');
    }
    if (
      Object.prototype.hasOwnProperty.call(next, 'selectionMenuVisible') &&
      !Object.is(this.selectionMenuVisible, next.selectionMenuVisible)
    ) {
      this.selectionMenuVisible = next.selectionMenuVisible!;
      changed.add('selectionMenuVisible');
    }
    if (changed.has('content'))
      tasks.push(Promise.resolve(this.onContentChange(this.content)));
    if (changed.size) this.notifyView();
    return Promise.all(tasks).then(() => undefined);
  }
}
