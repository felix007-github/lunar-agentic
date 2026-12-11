import type { CodeEditorController } from '@mache-hangar/lunar-editor-core/controllers/code-editor-controller';
import type { ControllerEvent } from '@mache-hangar/lunar-editor-core/controllers/controller';
import type { HtmlEditorController } from '../runtime/controllers/html-editor-controller';
import type { HtmlPreviewController } from '../runtime/controllers/html-preview-controller';
import type { LunarEditorController } from '../runtime/controllers/lunar-editor-controller';
type Handlers<C, K extends keyof C> = {
  [P in K as `on${Capitalize<P & string>}`]?: (
    detail: C[P] extends ControllerEvent<infer D> ? D : never
  ) => void;
};
export const htmlEvents = [
  'tableStateChange',
  'pageSectionClick',
  'reviewChangeResolved',
  'selectionMenuAction',
  'editorNodeClick',
  'sourceStateChange',
  'contentSnapshotChange',
  'sourceExportError',
  'sourceCheckpointChange',
  'aiEditPreviewChange',
  'historyStateChange',
  'selectionFormattingChange',
] as const;
export type HtmlEditorApi = Pick<
  HtmlEditorController,
  | 'getTableState'
  | 'runTableCommand'
  | 'getHistoryState'
  | 'undo'
  | 'redo'
  | 'getHtml'
  | 'getHtmlSnapshot'
  | 'getRemainingChangeCount'
  | 'focusFirstRemainingChange'
  | 'revealTarget'
  | 'setEditorMode'
  | 'getSourceState'
  | 'getSelectionFormattingState'
  | 'toggleInlineFormatting'
  | 'getAiContext'
  | 'getAiRetrievalCatalog'
  | 'holdAiSelection'
  | 'releaseAiSelection'
  | 'previewAiEditProposal'
  | 'getAiEditPreview'
  | 'revealAiEditPreviewChange'
  | 'revealAiEditNode'
  | 'acceptAiEditPreview'
  | 'rejectAiEditPreview'
  | 'getSourceHistoryState'
  | 'undoSourceCheckpoint'
  | 'redoSourceCheckpoint'
  | 'restoreLastSynchronizedSource'
  | 'whenReady'
>;
export type HtmlEditorProps = Partial<
  Pick<
    HtmlEditorController,
    | 'content'
    | 'activePageNumber'
    | 'scrollToPageToken'
    | 'richEditorClass'
    | 'showPageMarkers'
    | 'showSectionTags'
    | 'selectionMenuVisible'
  >
> &
  Handlers<HtmlEditorController, (typeof htmlEvents)[number]> & {
    className?: string;
    content: string;
    readOnly?: boolean;
    codeToolbarContainer?: HTMLElement | null;
  };
export const lunarEvents = [
  'tableStateChange',
  'pageSectionClick',
  'reviewChangeResolved',
  'selectionMenuAction',
  'editorNodeClick',
  'sourceStateChange',
  'sourceExportError',
  'aiEditPreviewChange',
  'historyStateChange',
  'selectionFormattingChange',
] as const;
export type LunarEditorApi = Pick<
  LunarEditorController,
  | 'getTableState'
  | 'runTableCommand'
  | 'getHtml'
  | 'getSourceCommit'
  | 'setHtml'
  | 'setSourceInput'
  | 'getSourceState'
  | 'getSelectionFormattingState'
  | 'getHistoryState'
  | 'undo'
  | 'redo'
  | 'toggleInlineFormatting'
  | 'getAiContext'
  | 'getAiRetrievalCatalog'
  | 'holdAiSelection'
  | 'releaseAiSelection'
  | 'previewAiEditProposal'
  | 'getAiEditPreview'
  | 'revealAiEditPreviewChange'
  | 'acceptAiEditPreview'
  | 'revealAiEditNode'
  | 'rejectAiEditPreview'
  | 'restoreLastSynchronizedSource'
  | 'countRemainingChangeTags'
  | 'focusFirstRemainingChange'
  | 'revealTarget'
  | 'revealActivePage'
  | 'getCurrentRevealTarget'
  | 'getScrollPosition'
  | 'restoreScrollPosition'
  | 'isChanged'
  | 'markClean'
  | 'whenReady'
>;
export type LunarEditorProps = Partial<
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
> &
  Handlers<LunarEditorController, (typeof lunarEvents)[number]> & {
    className?: string;
  };
export const codeEvents = [] as const;
export type CodeEditorApi = Pick<
  CodeEditorController,
  | 'getValue'
  | 'setValue'
  | 'layout'
  | 'revealTarget'
  | 'getCurrentRevealTarget'
  | 'getUserSelectionVersion'
  | 'isChanged'
  | 'markClean'
  | 'resetHistory'
  | 'formatDocument'
  | 'diff'
  | 'whenReady'
>;
export type CodeEditorProps = Partial<
  Pick<
    CodeEditorController,
    'content' | 'readonly' | 'isShowDiff' | 'format' | 'language'
  >
> &
  Handlers<CodeEditorController, (typeof codeEvents)[number]> & {
    className?: string;
  };
export const previewEvents = ['pageSectionClick'] as const;
export type HtmlPreviewApi = Pick<
  HtmlPreviewController,
  'getScrollPosition' | 'restoreScrollPosition' | 'whenReady'
>;
export type HtmlPreviewProps = Partial<
  Pick<
    HtmlPreviewController,
    | 'content'
    | 'activePageNumber'
    | 'scrollToPageToken'
    | 'showChangedText'
    | 'showPageMarkers'
  >
> &
  Handlers<HtmlPreviewController, (typeof previewEvents)[number]> & {
    className?: string;
  };
