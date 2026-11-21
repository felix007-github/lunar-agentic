import type { RichEditorWithScrollPosition } from '../utils/types';
import type { CodeEditorController } from '@mache-hangar/lunar-editor-core/controllers/code-editor-controller';
import type { HtmlPreviewController } from './html-preview-controller';
import type { LunarEditorController } from './lunar-editor-controller';
export type RichEditorPort = Pick<
  LunarEditorController,
  | 'getHtml'
  | 'getSourceCommit'
  | 'setHtml'
  | 'setSourceInput'
  | 'getSourceState'
  | 'getSelectionFormattingState'
  | 'getHistoryState'
  | 'getTableState'
  | 'runTableCommand'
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
> & { whenReady?: () => Promise<void> };
export type CodeEditorPort = Pick<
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
> & { whenReady?: () => Promise<void> };
export type PreviewEditorPort = Pick<
  HtmlPreviewController,
  'getScrollPosition' | 'restoreScrollPosition'
> & { whenReady?: () => Promise<void> };
export type RichEditorWithChangeState = RichEditorPort;
export type RichEditorWithSourceState = RichEditorPort;
export type RichEditorWithAiRetrieval = RichEditorPort;
export type RichEditorWithAiPreviewNavigation = RichEditorPort;
export type RichEditorWithSelectionFormatting = RichEditorPort;
export type RichEditorWithHistory = RichEditorPort;
export type CodeEditorWithSelectionVersion = CodeEditorPort;
export type CodeEditorWithSessionHistory = CodeEditorPort;
export type PreviewWithScrollPosition = PreviewEditorPort;
export type { RichEditorWithScrollPosition };
