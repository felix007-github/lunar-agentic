// @ts-nocheck
import { history, undo } from 'prosemirror-history';
import { EditorState, TextSelection } from 'prosemirror-state';
import {
  createToggleLunarInlineFormattingTransaction,
  getLunarSelectionFormattingState,
  LUNAR_INLINE_FORMATTING_TRANSACTION_META,
} from '../../components/wt-lunar-editor/core/selection/selection-formatting';
import { projectLunarHtml } from '../../components/wt-lunar-editor/core/schema';
import {
  createLunarSourceMapPlugin,
  findLunarPmTextPosition,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getSourceMutationSteps,
} from '../../components/wt-lunar-editor/core/source';

function createState(html: string) {
  const projection = projectLunarHtml(html, 12);
  return {
    projection,
    state: EditorState.create({
      doc: projection.doc,
      plugins: [
        createLunarSourceMapPlugin({
          document: projection.sourceDocument,
          sourceMap: projection.sourceMap,
          sourceGeneration: 7,
          status: 'synchronized',
          diagnostics: [],
        }),
        history(),
      ],
    }),
  };
}

function findSourceText(document, value: string) {
  const node = Array.from(document.nodes.values()).find(
    (candidate) => candidate.kind === 'text' && candidate.value === value,
  );
  expect(node).toBeDefined();
  return node!;
}

function selectSourceRange(
  state: EditorState,
  start: { sourceKey: string; offset: number },
  end: { sourceKey: string; offset: number },
) {
  const sourceState = getLunarSourceState(state)!;
  const from = findLunarPmTextPosition(
    sourceState.sourceMap,
    start.sourceKey,
    start.offset,
    1,
  );
  const to = findLunarPmTextPosition(
    sourceState.sourceMap,
    end.sourceKey,
    end.offset,
    -1,
  );
  expect(from).toBeDefined();
  expect(to).toBeDefined();
  return state.apply(state.tr.setSelection(TextSelection.create(
    state.doc,
    from!,
    to!,
  )));
}

function applyToggle(state: EditorState, tagName: string) {
  const result = createToggleLunarInlineFormattingTransaction(state, tagName);
  expect(result.kind).toBe('applied');
  return state.apply(result.transaction);
}

function runUndo(state: EditorState) {
  let transaction;
  expect(undo(state, (nextTransaction) => {
    transaction = nextTransaction;
  })).toBe(true);
  return state.apply(transaction!);
}

describe('Lunar selection formatting commands', () => {
  it.each(['b', 'i', 'u', 's', 'sup', 'sub'])(
    'toggles <%s> through one synchronized source transaction',
    (tagName) => {
      const html = '<p>Before report after</p>';
      const { projection, state: initialState } = createState(html);
      const sourceText = findSourceText(
        projection.sourceDocument,
        'Before report after',
      );
      const selectedState = selectSourceRange(
        initialState,
        { sourceKey: sourceText.key, offset: 7 },
        { sourceKey: sourceText.key, offset: 13 },
      );

      expect(getLunarSelectionFormattingState(selectedState)).toMatchObject({
        available: true,
        tags: { [tagName]: 'inactive' },
      });
      const formattedState = applyToggle(selectedState, tagName);
      expect(getLunarSourceSnapshot(formattedState)).toMatchObject({
        status: 'synchronized',
        html: `<p>Before <${tagName}>report</${tagName}> after</p>`,
      });
      expect(getLunarSelectionFormattingState(formattedState)).toMatchObject({
        available: true,
        tags: { [tagName]: 'active' },
      });

      const restoredState = applyToggle(formattedState, tagName);
      expect(getLunarSourceSnapshot(restoredState)).toMatchObject({
        status: 'synchronized',
        html,
      });
    },
  );

  it('fills a mixed bold selection and keeps the batch as one undo step', () => {
    const html = '<p><b>Alpha</b> Beta</p>';
    const { projection, state: initialState } = createState(html);
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const beta = findSourceText(projection.sourceDocument, ' Beta');
    const selectedState = selectSourceRange(
      initialState,
      { sourceKey: alpha.key, offset: 0 },
      { sourceKey: beta.key, offset: beta.value.length },
    );

    expect(getLunarSelectionFormattingState(selectedState).tags.b).toBe('mixed');
    const formatResult = createToggleLunarInlineFormattingTransaction(
      selectedState,
      'b',
    );
    expect(formatResult.kind).toBe('applied');
    expect(getSourceMutationSteps(formatResult.transaction.steps)).toHaveLength(1);
    expect(
      formatResult.transaction.getMeta(LUNAR_INLINE_FORMATTING_TRANSACTION_META),
    ).toMatchObject({ tagName: 'b', action: 'add' });
    const formattedState = selectedState.apply(formatResult.transaction);
    expect(getLunarSourceSnapshot(formattedState)).toMatchObject({
      status: 'synchronized',
      html: '<p><b>Alpha</b> <b>Beta</b></p>',
    });
    expect(getLunarSelectionFormattingState(formattedState).tags.b).toBe('active');

    const unformattedState = applyToggle(formattedState, 'b');
    expect(getLunarSourceSnapshot(unformattedState)?.html).toBe(
      '<p>Alpha Beta</p>',
    );

    const undoneState = runUndo(formattedState);
    expect(getLunarSourceSnapshot(undoneState)).toMatchObject({
      status: 'synchronized',
      html,
    });
  });

  it.each(['b', 'i', 'u', 's', 'sup', 'sub'])(
    'formats <%s> across sibling list items',
    (tagName) => {
      const html = [
        '<ul>',
        '<li>First alpha</li>',
        '<li>Second beta</li>',
        '<li>Third gamma</li>',
        '</ul>',
      ].join('');
      const { projection, state: initialState } = createState(html);
      const first = findSourceText(projection.sourceDocument, 'First alpha');
      const third = findSourceText(projection.sourceDocument, 'Third gamma');
      const selectedState = selectSourceRange(
        initialState,
        { sourceKey: first.key, offset: 6 },
        { sourceKey: third.key, offset: 5 },
      );

      expect(getLunarSelectionFormattingState(selectedState)).toMatchObject({
        available: true,
        tags: { [tagName]: 'inactive' },
      });
      const formattedState = applyToggle(selectedState, tagName);
      expect(getLunarSourceSnapshot(formattedState)).toMatchObject({
        status: 'synchronized',
        html: [
          '<ul>',
          `<li>First <${tagName}>alpha</${tagName}></li>`,
          `<li><${tagName}>Second beta</${tagName}></li>`,
          `<li><${tagName}>Third</${tagName}> gamma</li>`,
          '</ul>',
        ].join(''),
      });
      expect(
        getLunarSelectionFormattingState(formattedState).tags[tagName],
      ).toBe('active');

      const restoredState = applyToggle(formattedState, tagName);
      expect(getLunarSourceSnapshot(restoredState)?.html).toBe(html);
      expect(getLunarSourceSnapshot(runUndo(formattedState))?.html).toBe(html);
    },
  );

  it('switches subscript to superscript without combining both tags', () => {
    const { projection, state: initialState } = createState(
      '<p>H<sub>2</sub>O</p>',
    );
    const two = findSourceText(projection.sourceDocument, '2');
    const selectedState = selectSourceRange(
      initialState,
      { sourceKey: two.key, offset: 0 },
      { sourceKey: two.key, offset: 1 },
    );
    expect(getLunarSelectionFormattingState(selectedState).tags.sub).toBe(
      'active',
    );

    const superscriptState = applyToggle(selectedState, 'sup');
    expect(getLunarSourceSnapshot(superscriptState)?.html).toBe(
      '<p>H<sup>2</sup>O</p>',
    );
    expect(getLunarSelectionFormattingState(superscriptState).tags).toMatchObject({
      sup: 'active',
      sub: 'inactive',
    });
  });

  it('disables inline formatting for a code-block selection', () => {
    const { projection, state: initialState } = createState(
      '<pre>sample</pre>',
    );
    const sample = findSourceText(projection.sourceDocument, 'sample');
    const selectedState = selectSourceRange(
      initialState,
      { sourceKey: sample.key, offset: 0 },
      { sourceKey: sample.key, offset: sample.value.length },
    );

    expect(getLunarSelectionFormattingState(selectedState).available).toBe(false);
    expect(
      createToggleLunarInlineFormattingTransaction(selectedState, 'b').kind,
    ).toBe('rejected');
  });
});
