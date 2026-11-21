// @ts-nocheck
import {
  history,
  undo,
  EditorState,
  TextSelection,
} from '@mache-hangar/lunar-editor-core/pm';
import {
  createToggleLunarInlineFormattingTransaction,
  getLunarSelectionFormattingState,
  LUNAR_INLINE_FORMATTING_TRANSACTION_META,
} from '@mache-hangar/lunar-editor-core/selection/selection-formatting';
import { projectLunarHtml } from '../runtime/schema/index';
import {
  createLunarSourceMapPlugin,
  findLunarPmTextPosition,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getSourceMutationSteps,
  lunarSourceMapPluginKey,
} from '../runtime/source/index';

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
    (candidate) => candidate.kind === 'text' && candidate.value === value
  );
  expect(node).toBeDefined();
  return node!;
}

function selectSourceRange(
  state: EditorState,
  start: { sourceKey: string; offset: number },
  end: { sourceKey: string; offset: number }
) {
  const sourceState = getLunarSourceState(state)!;
  const from = findLunarPmTextPosition(
    sourceState.sourceMap,
    start.sourceKey,
    start.offset,
    1
  );
  const to = findLunarPmTextPosition(
    sourceState.sourceMap,
    end.sourceKey,
    end.offset,
    -1
  );
  expect(from).toBeDefined();
  expect(to).toBeDefined();
  return state.apply(
    state.tr.setSelection(TextSelection.create(state.doc, from!, to!))
  );
}

function applyToggle(state: EditorState, tagName: string) {
  const result = createToggleLunarInlineFormattingTransaction(state, tagName);
  expect(result).toMatchObject({ kind: 'applied' });
  return state.apply(result.transaction);
}

function runUndo(state: EditorState) {
  let transaction;
  expect(
    undo(state, (nextTransaction) => {
      transaction = nextTransaction;
    })
  ).toBe(true);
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
        'Before report after'
      );
      const selectedState = selectSourceRange(
        initialState,
        { sourceKey: sourceText.key, offset: 7 },
        { sourceKey: sourceText.key, offset: 13 }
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
    }
  );

  it('fills a mixed bold selection and keeps the batch as one undo step', () => {
    const html = '<p><b>Alpha</b> Beta</p>';
    const { projection, state: initialState } = createState(html);
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const beta = findSourceText(projection.sourceDocument, ' Beta');
    const selectedState = selectSourceRange(
      initialState,
      { sourceKey: alpha.key, offset: 0 },
      { sourceKey: beta.key, offset: beta.value.length }
    );

    expect(getLunarSelectionFormattingState(selectedState).tags.b).toBe(
      'mixed'
    );
    const formatResult = createToggleLunarInlineFormattingTransaction(
      selectedState,
      'b'
    );
    expect(formatResult.kind).toBe('applied');
    expect(getSourceMutationSteps(formatResult.transaction.steps)).toHaveLength(
      1
    );
    expect(
      formatResult.transaction.getMeta(LUNAR_INLINE_FORMATTING_TRANSACTION_META)
    ).toMatchObject({ tagName: 'b', action: 'add' });
    const formattedState = selectedState.apply(formatResult.transaction);
    expect(getLunarSourceSnapshot(formattedState)).toMatchObject({
      status: 'synchronized',
      html: '<p><b>Alpha</b> <b>Beta</b></p>',
    });
    expect(getLunarSelectionFormattingState(formattedState).tags.b).toBe(
      'active'
    );

    const unformattedState = applyToggle(formattedState, 'b');
    expect(getLunarSourceSnapshot(unformattedState)?.html).toBe(
      '<p>Alpha Beta</p>'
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
        { sourceKey: third.key, offset: 5 }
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
        getLunarSelectionFormattingState(formattedState).tags[tagName]
      ).toBe('active');

      const restoredState = applyToggle(formattedState, tagName);
      expect(getLunarSourceSnapshot(restoredState)?.html).toBe(html);
      expect(getLunarSourceSnapshot(runUndo(formattedState))?.html).toBe(html);
    }
  );

  it.each(['b', 'i', 'u', 's', 'sup', 'sub'])(
    'formats <%s> from a parent clause into a child clause without changing hierarchy',
    (tagName) => {
      const html = [
        '<div data-type="paragraph" id="clause-h">',
        '<p><span data-type="designator">(h)</span> maintain contact and develop relations</p>',
        '<div data-type="subparagraph" id="clause-i">',
        '<p><span data-type="designator">(i)</span> encouraging development of high standards</p>',
        '</div>',
        '<div data-type="subparagraph" id="clause-ii"><p>Untouched child</p></div>',
        '</div>',
        '<p>Untouched sibling</p>',
      ].join('');
      const { projection, state: initialState } = createState(html);
      const parent = findSourceText(
        projection.sourceDocument,
        ' maintain contact and develop relations'
      );
      const child = findSourceText(
        projection.sourceDocument,
        ' encouraging development of high standards'
      );
      const selectedState = selectSourceRange(
        initialState,
        { sourceKey: parent.key, offset: 10 },
        { sourceKey: child.key, offset: ' encouraging development'.length }
      );
      expect(getLunarSelectionFormattingState(selectedState).available).toBe(
        true
      );

      const formattedState = applyToggle(selectedState, tagName);
      expect(getLunarSourceSnapshot(formattedState)).toMatchObject({
        status: 'synchronized',
        html: html
          .replace(
            'contact and develop relations',
            `<${tagName}>contact and develop relations</${tagName}>`
          )
          .replace(
            '(i)</span> encouraging development',
            `<${tagName}>(i)</${tagName}></span> <${tagName}>encouraging development</${tagName}>`
          ),
      });
      expect(
        getLunarSelectionFormattingState(formattedState).tags[tagName]
      ).toBe('active');
      expect(
        getLunarSourceSnapshot(applyToggle(formattedState, tagName))?.html
      ).toBe(html);
      expect(getLunarSourceSnapshot(runUndo(formattedState))?.html).toBe(html);
    }
  );

  it('formats a backward selection through nested list levels and fills mixed formatting', () => {
    const html =
      '<ul><li>Parent <b>alpha</b><ul><li>Child beta<ul><li>Deep gamma</li></ul></li><li>Untouched child</li></ul></li><li>Untouched sibling</li></ul>';
    const { projection, state: initialState } = createState(html);
    const parent = findSourceText(projection.sourceDocument, 'Parent ');
    const deep = findSourceText(projection.sourceDocument, 'Deep gamma');
    const forwardState = selectSourceRange(
      initialState,
      { sourceKey: parent.key, offset: 0 },
      { sourceKey: deep.key, offset: 4 }
    );
    const selectedState = forwardState.apply(
      forwardState.tr.setSelection(
        TextSelection.create(
          forwardState.doc,
          forwardState.selection.to,
          forwardState.selection.from
        )
      )
    );
    const selectedText = selectedState.doc.textBetween(
      selectedState.selection.from,
      selectedState.selection.to
    );
    expect(getLunarSelectionFormattingState(selectedState).tags.b).toBe(
      'mixed'
    );

    const result = createToggleLunarInlineFormattingTransaction(
      selectedState,
      'b'
    );
    expect(result).toMatchObject({ kind: 'applied' });
    expect(getSourceMutationSteps(result.transaction.steps)).toHaveLength(1);
    const formattedState = selectedState.apply(result.transaction);
    expect(getLunarSourceSnapshot(formattedState)).toMatchObject({
      status: 'synchronized',
      html: html
        .replace('Parent ', '<b>Parent</b> ')
        .replace('Child beta', '<b>Child beta</b>')
        .replace('Deep gamma', '<b>Deep</b> gamma'),
    });
    expect(formattedState.selection.anchor).toBeGreaterThan(
      formattedState.selection.head
    );
    expect(
      formattedState.doc.textBetween(
        formattedState.selection.from,
        formattedState.selection.to
      )
    ).toBe(selectedText);
    expect(getLunarSelectionFormattingState(formattedState).tags.b).toBe(
      'active'
    );

    const unformattedState = applyToggle(formattedState, 'b');
    expect(getLunarSourceSnapshot(unformattedState)).toMatchObject({
      status: 'synchronized',
      html: html.replace('<b>alpha</b>', 'alpha'),
    });
    expect(getLunarSourceSnapshot(runUndo(formattedState))?.html).toBe(html);
  });

  it('does not partially format a selection containing an unsupported block', () => {
    const html =
      '<div><p>First text</p><pre>Code text</pre><div><p>Last text</p></div></div>';
    const { projection, state: initialState } = createState(html);
    const first = findSourceText(projection.sourceDocument, 'First text');
    const last = findSourceText(projection.sourceDocument, 'Last text');
    const state = selectSourceRange(
      initialState,
      { sourceKey: first.key, offset: 0 },
      { sourceKey: last.key, offset: last.value.length }
    );
    expect(getLunarSelectionFormattingState(state).available).toBe(false);
    expect(createToggleLunarInlineFormattingTransaction(state, 'b').kind).toBe(
      'rejected'
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('rejects the entire selection if visible text is missing from the source map', () => {
    const html =
      '<div><p>First text</p><div><p>Missing text</p><p>Last text</p></div></div>';
    const { projection, state: initialState } = createState(html);
    const first = findSourceText(projection.sourceDocument, 'First text');
    const missing = findSourceText(projection.sourceDocument, 'Missing text');
    const last = findSourceText(projection.sourceDocument, 'Last text');
    const selectedState = selectSourceRange(
      initialState,
      { sourceKey: first.key, offset: 0 },
      { sourceKey: last.key, offset: last.value.length }
    );
    const sourceState = getLunarSourceState(selectedState)!;
    const state = selectedState.apply(
      selectedState.tr.setMeta(lunarSourceMapPluginKey, {
        reset: {
          ...sourceState,
          sourceMap: {
            ...sourceState.sourceMap,
            textSpans: sourceState.sourceMap.textSpans.filter(
              (span) => span.sourceKey !== missing.key
            ),
          },
        },
      })
    );
    expect(getLunarSelectionFormattingState(state).available).toBe(false);
    expect(
      createToggleLunarInlineFormattingTransaction(state, 'b')
    ).toMatchObject({
      kind: 'rejected',
      message: 'The selected text is not fully mapped to editor source.',
    });
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('switches subscript to superscript without combining both tags', () => {
    const { projection, state: initialState } = createState(
      '<p>H<sub>2</sub>O</p>'
    );
    const two = findSourceText(projection.sourceDocument, '2');
    const selectedState = selectSourceRange(
      initialState,
      { sourceKey: two.key, offset: 0 },
      { sourceKey: two.key, offset: 1 }
    );
    expect(getLunarSelectionFormattingState(selectedState).tags.sub).toBe(
      'active'
    );

    const superscriptState = applyToggle(selectedState, 'sup');
    expect(getLunarSourceSnapshot(superscriptState)?.html).toBe(
      '<p>H<sup>2</sup>O</p>'
    );
    expect(
      getLunarSelectionFormattingState(superscriptState).tags
    ).toMatchObject({
      sup: 'active',
      sub: 'inactive',
    });
  });

  it('disables inline formatting for a code-block selection', () => {
    const { projection, state: initialState } =
      createState('<pre>sample</pre>');
    const sample = findSourceText(projection.sourceDocument, 'sample');
    const selectedState = selectSourceRange(
      initialState,
      { sourceKey: sample.key, offset: 0 },
      { sourceKey: sample.key, offset: sample.value.length }
    );

    expect(getLunarSelectionFormattingState(selectedState).available).toBe(
      false
    );
    expect(
      createToggleLunarInlineFormattingTransaction(selectedState, 'b').kind
    ).toBe('rejected');
  });
});
