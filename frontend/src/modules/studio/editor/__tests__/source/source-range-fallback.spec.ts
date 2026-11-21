// @ts-nocheck
import {
  closeHistory,
  history,
  redo,
  undo,
  EditorState,
} from '@mache-hangar/lunar-editor-core/pm';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  compileSourceRangeFallback,
  createLunarSourceMapPlugin,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getLunarSourceTextSpans,
  getSourceMutationSteps,
  setLunarSourceCompileFailure,
} from '../../runtime/source/index';

function createState(html: string) {
  const projection = projectLunarHtml(html);
  return EditorState.create({
    doc: projection.doc,
    plugins: [
      createLunarSourceMapPlugin({
        document: projection.sourceDocument,
        sourceMap: projection.sourceMap,
      }),
      history(),
    ],
  });
}

function compileTransaction(state: EditorState, transaction) {
  const sourceState = getLunarSourceState(state)!;
  const result = compileSourceRangeFallback(
    transaction,
    sourceState.document,
    sourceState.sourceMap
  );
  if (result.kind === 'unsupported') {
    setLunarSourceCompileFailure(result.transaction, {
      code: result.code,
      message: result.message,
    });
  }
  return result;
}

function applyTextTransaction(state: EditorState, transaction) {
  const result = compileTransaction(state, transaction);
  expect(result.kind).toBe('compiled');
  expect(
    getSourceMutationSteps(result.transaction.steps)[0].sourceMap
  ).toBeDefined();
  return state.apply(result.transaction);
}

function runHistoryCommand(state: EditorState, command: typeof undo) {
  let nextState: EditorState | undefined;
  const handled = command(state, (transaction) => {
    const result = compileTransaction(state, transaction);
    expect(result.kind).toBe('skipped');
    nextState = state.apply(result.transaction);
  });
  expect(handled).toBe(true);
  expect(nextState).toBeDefined();
  return nextState!;
}

function findExactTextSpan(state: EditorState, text: string) {
  const sourceState = getLunarSourceState(state)!;
  const sourceText = Array.from(sourceState.document.nodes.values()).find(
    (node) => node.kind === 'text' && node.value.includes(text)
  );
  expect(sourceText?.kind).toBe('text');
  const sourceOffset = sourceText.value.indexOf(text);
  const span = getLunarSourceTextSpans(sourceState.sourceMap).find(
    (candidate) =>
      candidate.sourceKey === sourceText.key &&
      candidate.exact &&
      candidate.sourceFrom <= sourceOffset &&
      sourceOffset + text.length <= candidate.sourceTo
  );
  expect(span).toBeDefined();
  return {
    sourceOffset,
    span: span!,
  };
}

describe('source range fallback', () => {
  it('reprojects inserted text and canonicalizes the edited text node', () => {
    let state = createState("<p id='line'>A&nbsp;Beta</p>");
    const { sourceOffset, span } = findExactTextSpan(state, 'Beta');
    const position = span.pmFrom + sourceOffset - span.sourceFrom + 1;
    const result = compileTransaction(
      state,
      state.tr.insertText('X', position)
    );
    expect(result.kind).toBe('compiled');
    const sourceStep = getSourceMutationSteps(result.transaction.steps)[0];
    expect(sourceStep.sourceMap).toBeDefined();
    expect(sourceStep.toJSON()).not.toHaveProperty('projectionChanges');
    expect(sourceStep.toJSON()).not.toHaveProperty('inverseProjectionChanges');
    state = state.apply(result.transaction);

    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      sourceRevision: 1,
      html: "<p id='line'>A\u00a0BXeta</p>",
    });
  });

  it('reprojects deletion inside one exact source text span', () => {
    let state = createState('<p id="line">Alpha Beta</p>');
    const { sourceOffset, span } = findExactTextSpan(state, 'Beta');
    const from = span.pmFrom + sourceOffset - span.sourceFrom;

    state = applyTextTransaction(state, state.tr.delete(from, from + 2));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="line">Alpha ta</p>'
    );
  });

  it('rebuilds an exact SourceMap across consecutive input', () => {
    let state = createState('<p>Beta</p>');
    let span = getLunarSourceState(state)!.sourceMap.textSpans[0];

    state = applyTextTransaction(
      state,
      closeHistory(state.tr.insertText('X', span.pmTo))
    );
    span = getLunarSourceTextSpans(getLunarSourceState(state)!.sourceMap).find(
      (candidate) => candidate.exact
    )!;
    state = applyTextTransaction(
      state,
      closeHistory(state.tr.insertText('Y', span.pmTo))
    );

    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      sourceRevision: 2,
      html: '<p>BetaXY</p>',
    });
  });

  it('retains a zero-length source anchor after deleting all text', () => {
    let state = createState('<p>Beta</p>');
    const span = getLunarSourceState(state)!.sourceMap.textSpans[0];

    state = applyTextTransaction(
      state,
      closeHistory(state.tr.delete(span.pmFrom, span.pmTo))
    );
    const emptySpan = getLunarSourceTextSpans(
      getLunarSourceState(state)!.sourceMap
    ).find(
      (candidate) => candidate.exact && candidate.pmFrom === candidate.pmTo
    );
    expect(emptySpan).toBeDefined();

    state = applyTextTransaction(
      state,
      closeHistory(state.tr.insertText('New', emptySpan!.pmFrom))
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>New</p>');
  });

  it('undoes and redoes the source mutation with its replacement SourceMap', () => {
    let state = createState('<p>Beta</p>');
    let span = getLunarSourceState(state)!.sourceMap.textSpans[0];
    state = applyTextTransaction(
      state,
      closeHistory(state.tr.insertText('X', span.pmTo))
    );
    span = getLunarSourceTextSpans(getLunarSourceState(state)!.sourceMap).find(
      (candidate) => candidate.exact
    )!;
    state = applyTextTransaction(
      state,
      closeHistory(state.tr.insertText('Y', span.pmTo))
    );

    state = runHistoryCommand(state, undo);
    expect(state.doc.textContent).toBe('BetaX');
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>BetaX</p>');

    state = runHistoryCommand(state, undo);
    expect(state.doc.textContent).toBe('Beta');
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>Beta</p>');

    state = runHistoryCommand(state, redo);
    expect(state.doc.textContent).toBe('BetaX');
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>BetaX</p>');

    state = runHistoryCommand(state, redo);
    expect(state.doc.textContent).toBe('BetaXY');
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>BetaXY</p>');
  });

  it('rejects a cross-paragraph edit instead of guessing', () => {
    let state = createState('<p>One</p><p>Two</p>');
    const spans = getLunarSourceState(state)!.sourceMap.textSpans;
    const result = compileTransaction(
      state,
      state.tr.delete(spans[0].pmTo, spans[1].pmFrom)
    );

    expect(result.kind).toBe('unsupported');
    state = state.apply(result.transaction);
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'untracked',
      html: '<p>One</p><p>Two</p>',
    });
  });
});
