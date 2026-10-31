import { baseKeymap } from 'prosemirror-commands';
import { history, redo, undo } from 'prosemirror-history';
import { keymap } from 'prosemirror-keymap';
import { EditorState } from 'prosemirror-state';
import { EditorView } from 'prosemirror-view';
import {
  createAiEditPreviewPlugin,
  createAiSelectionAnchorPlugin,
  getAiEditPreviewSnapshot,
  getAiEditPreviewState,
  type AiEditPreviewSnapshot,
} from './ai';
import {
  createLunarDecorationsPlugin,
  createLunarTargetHighlightPlugin,
} from './decorations';
import { createMathInputPlugin } from './math/math-input';
import { MathNodeView } from './math/math-node-view';
import { projectLunarHtml } from './schema';
import { getLunarHistoryState, type LunarHistoryState } from './history';
import { TableNodeView } from './schema/table-node-view';
import {
  getLunarSelectionFormattingState,
  toggleLunarInlineFormattingCommand,
  type LunarSelectionFormattingState,
} from './selection/selection-formatting';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  exportLunarSourceCommit,
  exportLunarSourceHtml,
  getLunarSourceStatus,
  getLunarSourceSnapshot,
  setLunarSourceState,
  type LunarSourceState,
  type LunarSourceStatusDetail,
} from './source';

export type CreateLunarEditorOptions = {
  editable: () => boolean;
  editorClass: () => string;
  html: string;
  sourceGeneration?: number;
  sourceRevision?: number;
  onDocChanged: () => void;
  onHistoryStateChange?: (detail: LunarHistoryState) => void;
  onAiEditPreviewChange?: (detail: AiEditPreviewSnapshot) => void;
  onSelectionFormattingChange?: (
    detail: LunarSelectionFormattingState,
  ) => void;
  onSourceStateChange?: (detail: LunarSourceStatusDetail) => void;
};

function createPlugins(
  sourceState: LunarSourceState,
  editable: () => boolean,
) {
  const bold = toggleLunarInlineFormattingCommand('b');
  const italic = toggleLunarInlineFormattingCommand('i');
  const underline = toggleLunarInlineFormattingCommand('u');
  return [
    createLunarSourceMapPlugin(sourceState),
    history(),
    createMathInputPlugin(),
    keymap({
      'Mod-b': (state, dispatch) => editable() && bold(state, dispatch),
      'Mod-i': (state, dispatch) => editable() && italic(state, dispatch),
      'Mod-u': (state, dispatch) => editable() && underline(state, dispatch),
      'Mod-z': undo,
      'Mod-y': redo,
      'Mod-Shift-z': redo,
    }),
    keymap(baseKeymap),
    createLunarDecorationsPlugin(),
    createLunarTargetHighlightPlugin(),
    createAiSelectionAnchorPlugin(),
    createAiEditPreviewPlugin(),
  ];
}

export function createLunarEditor(
  mount: HTMLElement,
  options: CreateLunarEditorOptions,
) {
  const projection = projectLunarHtml(options.html, options.sourceRevision);
  const sourceState = {
    document: projection.sourceDocument,
    sourceMap: projection.sourceMap,
    sourceGeneration: options.sourceGeneration || 0,
    status: 'synchronized' as const,
    diagnostics: [],
  };
  const plugins = createPlugins(sourceState, options.editable);
  const view = new EditorView(mount, {
    state: EditorState.create({
      doc: projection.doc,
      plugins,
    }),
    attributes: {
      class: `${options.editorClass()} lunar-editor__document`,
    },
    nodeViews: {
      math_block: (node, view, getPos) => new MathNodeView(node, view, getPos),
      math_inline: (node, view, getPos) => new MathNodeView(node, view, getPos),
      table: (node) => new TableNodeView(node),
    },
    editable: options.editable,
    dispatchTransaction: (transaction) => {
      const previousHistory = getLunarHistoryState(view.state);
      const previousPreviewState = getAiEditPreviewState(view.state);
      const preparedTransaction = compileLunarSourceTransaction(view.state, transaction);
      view.updateState(view.state.apply(preparedTransaction));
      const nextHistory = getLunarHistoryState(view.state);
      if (previousHistory.canUndo !== nextHistory.canUndo || previousHistory.canRedo !== nextHistory.canRedo) {
        options.onHistoryStateChange?.(nextHistory);
      }
      options.onSelectionFormattingChange?.(
        getLunarSelectionFormattingState(view.state),
      );
      const nextPreviewState = getAiEditPreviewState(view.state);
      if (
        previousPreviewState?.preview !== nextPreviewState?.preview ||
        previousPreviewState?.stale !== nextPreviewState?.stale
      ) {
        options.onAiEditPreviewChange?.(getAiEditPreviewSnapshot(view.state));
      }
      if (preparedTransaction.docChanged) {
        options.onDocChanged();
        const sourceStatus = getLunarSourceStatus(view.state);
        if (sourceStatus) {
          options.onSourceStateChange?.(sourceStatus);
        }
      }
    },
  });
  return view;
}

export function setLunarEditorHtml(
  view: EditorView,
  html: string,
  sourceRevision = 0,
  sourceGeneration = 0,
) {
  const projection = projectLunarHtml(html, sourceRevision);
  const state = EditorState.create({
    doc: projection.doc,
    plugins: view.state.plugins,
  });
  view.updateState(state.apply(setLunarSourceState(state.tr, {
    document: projection.sourceDocument,
    sourceMap: projection.sourceMap,
    sourceGeneration,
  })));
}

export function getLunarEditorSourceHtml(view: EditorView | undefined) {
  return exportLunarSourceHtml(view?.state);
}

export function getLunarEditorSourceCommit(
  view: EditorView | undefined,
) {
  return exportLunarSourceCommit(view?.state);
}

export function getLunarEditorSourceSnapshot(view: EditorView | undefined) {
  return getLunarSourceSnapshot(view?.state);
}

export function getLunarEditorSourceStatus(view: EditorView | undefined) {
  return getLunarSourceStatus(view?.state);
}
