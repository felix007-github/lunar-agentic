import type {
  EditorScrollPosition,
  RichEditorNodeClickDetail,
  RichEditorWithScrollPosition,
  LunarSourceCommit,
  LunarSourceVersion,
} from '../../utils/types';
import type { AiEditNodeReference, AiRetrievalCatalogResult } from '../wt-lunar-editor/core/ai';
import type { LunarSourceSnapshot } from '../wt-lunar-editor/core/source';
import type { LunarHistoryState } from '../wt-lunar-editor/core/history';
import type {
  LunarSelectionFormattingState,
  LunarSelectionFormattingTagName,
} from '../wt-lunar-editor/core/selection/selection-formatting';

export type CodeEditorWithSelectionVersion = HTMLWtCodeEditorElement & {
  getUserSelectionVersion?: () => Promise<number>;
};

export type CodeEditorWithSessionHistory = HTMLWtCodeEditorElement & {
  resetHistory?: () => Promise<void>;
};

export type RichEditorWithChangeState = HTMLWtLunarEditorElement & {
  isChanged?: () => Promise<boolean>;
  markClean?: () => Promise<void>;
  getCurrentRevealTarget?: () => Promise<RichEditorNodeClickDetail>;
};

export type RichEditorWithSourceState = HTMLWtLunarEditorElement & {
  getSourceState?: () => Promise<LunarSourceSnapshot | undefined>;
  getSourceCommit: () => Promise<LunarSourceCommit | undefined>;
  setSourceInput: (
    html: string,
    sourceVersion: LunarSourceVersion,
  ) => Promise<void>;
  restoreLastSynchronizedSource?: () => Promise<boolean>;
};

export type RichEditorWithAiRetrieval = HTMLWtLunarEditorElement & {
  getAiRetrievalCatalog?: () => Promise<AiRetrievalCatalogResult>;
};

export type RichEditorWithAiPreviewNavigation = HTMLWtLunarEditorElement & {
  revealAiEditPreviewChange?: (operationId: string) => Promise<boolean>;
  revealAiEditNode?: (reference: AiEditNodeReference) => Promise<boolean>;
};

export type RichEditorWithSelectionFormatting = HTMLWtLunarEditorElement & {
  getSelectionFormattingState?: () =>
    Promise<LunarSelectionFormattingState>;
  toggleInlineFormatting?: (
    tagName: LunarSelectionFormattingTagName,
  ) => Promise<boolean>;
};

export type RichEditorWithHistory = HTMLWtLunarEditorElement & {
  getHistoryState?: () => Promise<LunarHistoryState>;
  undo?: () => Promise<boolean>;
  redo?: () => Promise<boolean>;
};

export type PreviewWithScrollPosition = HTMLWtHtmlPreviewElement & {
  getScrollPosition?: () => Promise<EditorScrollPosition>;
  restoreScrollPosition?: (position: EditorScrollPosition) => Promise<void>;
};

export type { RichEditorWithScrollPosition };
