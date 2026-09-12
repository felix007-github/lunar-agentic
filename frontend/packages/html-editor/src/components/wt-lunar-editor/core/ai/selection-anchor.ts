import {
  Plugin,
  PluginKey,
  TextSelection,
  type EditorState,
  type Transaction,
} from 'prosemirror-state';
import { Decoration, DecorationSet, type EditorView } from 'prosemirror-view';

export type AiSelectionAnchorState = {
  from?: number;
  to?: number;
  decorations: DecorationSet;
};

type AiSelectionAnchorMeta =
  | { clear: true }
  | { from: number; to: number };

const selectionAnchorKey = new PluginKey<AiSelectionAnchorState>(
  'lunar-ai-selection-anchor',
);

function emptyState(): AiSelectionAnchorState {
  return { decorations: DecorationSet.empty };
}

function createAnchorState(state: EditorState, from: number, to: number) {
  return {
    from,
    to,
    decorations: DecorationSet.create(state.doc, [
      Decoration.inline(from, to, {
        class: 'lunar-ai-selection-anchor',
        'data-ai-selection-anchor': 'true',
      }),
    ]),
  };
}

export function createAiSelectionAnchorPlugin() {
  return new Plugin<AiSelectionAnchorState>({
    key: selectionAnchorKey,
    state: {
      init: emptyState,
      apply: (transaction, value, _oldState, newState) => {
        const meta = transaction.getMeta(selectionAnchorKey) as
          | AiSelectionAnchorMeta
          | undefined;
        if (meta && 'clear' in meta) {
          return emptyState();
        }
        if (meta && 'from' in meta) {
          return createAnchorState(newState, meta.from, meta.to);
        }
        if (
          value.from !== undefined &&
          (transaction.docChanged || transaction.selectionSet)
        ) {
          return emptyState();
        }
        return value;
      },
    },
    props: {
      decorations: (state) =>
        selectionAnchorKey.getState(state)?.decorations,
      handleDOMEvents: {
        focus: (view) => {
          if (getAiSelectionAnchorState(view.state)?.from !== undefined) {
            releaseAiSelection(view, true);
          }
          return false;
        },
      },
    },
  });
}

export function setAiSelectionAnchor(
  transaction: Transaction,
  from: number,
  to: number,
) {
  return transaction.setMeta(selectionAnchorKey, {
    from,
    to,
  } satisfies AiSelectionAnchorMeta);
}

export function clearAiSelectionAnchor(transaction: Transaction) {
  return transaction.setMeta(selectionAnchorKey, {
    clear: true,
  } satisfies AiSelectionAnchorMeta);
}

export function getAiSelectionAnchorState(state: EditorState | undefined) {
  return state ? selectionAnchorKey.getState(state) : undefined;
}

export function holdAiSelection(view: EditorView) {
  const { selection } = view.state;
  if (!(selection instanceof TextSelection) || selection.empty) {
    return false;
  }
  view.dispatch(
    setAiSelectionAnchor(view.state.tr, selection.from, selection.to),
  );
  return true;
}

export function releaseAiSelection(view: EditorView, collapse = false) {
  if (getAiSelectionAnchorState(view.state)?.from === undefined) {
    return false;
  }
  const transaction = clearAiSelectionAnchor(view.state.tr);
  const { selection } = view.state;
  if (collapse && selection instanceof TextSelection && !selection.empty) {
    transaction.setSelection(
      TextSelection.create(transaction.doc, selection.head),
    );
  }
  view.dispatch(transaction);
  return true;
}
