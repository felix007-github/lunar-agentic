// @ts-nocheck
import { EditorState, TextSelection } from 'prosemirror-state';
import {
  createAiSelectionAnchorPlugin,
  getAiSelectionAnchorState,
  holdAiSelection,
  releaseAiSelection,
} from '../../../components/wt-lunar-editor/core/ai';
import { projectLunarHtml } from '../../../components/wt-lunar-editor/core/schema';

function createView(html: string) {
  const projection = projectLunarHtml(html, 0);
  const view = {
    state: EditorState.create({
      doc: projection.doc,
      plugins: [createAiSelectionAnchorPlugin()],
    }),
    dispatch(transaction) {
      this.state = this.state.apply(transaction);
    },
  };
  return view;
}

function selectText(view, from: number, to: number) {
  view.dispatch(
    view.state.tr.setSelection(TextSelection.create(view.state.doc, from, to)),
  );
}

describe('Lunar AI selection anchor', () => {
  it('keeps a selected text range decorated until it is released', () => {
    const view = createView('<p>Beta</p>');
    selectText(view, 1, 5);

    expect(holdAiSelection(view)).toBe(true);
    const anchor = getAiSelectionAnchorState(view.state);
    expect(anchor).toMatchObject({ from: 1, to: 5 });
    expect(anchor.decorations.find()).toHaveLength(1);
    expect(anchor.decorations.find()[0].type.attrs).toMatchObject({
      class: 'lunar-ai-selection-anchor',
      'data-ai-selection-anchor': 'true',
    });

    expect(releaseAiSelection(view)).toBe(true);
    expect(getAiSelectionAnchorState(view.state)?.decorations.find()).toEqual([]);
  });

  it('does not anchor an empty cursor and clears an anchor after document edits', () => {
    const view = createView('<p>Beta</p>');
    expect(holdAiSelection(view)).toBe(false);

    selectText(view, 1, 5);
    expect(holdAiSelection(view)).toBe(true);
    view.dispatch(view.state.tr.insertText('X', 1, 1));

    expect(getAiSelectionAnchorState(view.state)?.from).toBeUndefined();
    expect(getAiSelectionAnchorState(view.state)?.decorations.find()).toEqual([]);
  });

  it('collapses the held selection when the editor regains focus', () => {
    const view = createView('<p>Beta</p>');
    selectText(view, 1, 5);
    expect(holdAiSelection(view)).toBe(true);

    const focusHandler = view.state.plugins[0].props.handleDOMEvents.focus;
    expect(focusHandler(view, new FocusEvent('focus'))).toBe(false);

    expect(view.state.selection.empty).toBe(true);
    expect(view.state.selection.from).toBe(5);
    expect(getAiSelectionAnchorState(view.state)?.from).toBeUndefined();
  });
});
