// @ts-nocheck
import { history, redo, undo, EditorState } from '@mache-hangar/lunar-editor-core/pm';
import { getLunarReviewRanges } from '../../plugins/decorations/index';
import { lunarSchema, projectLunarHtml } from '../../runtime/schema/index';
import {
  createLunarSourceMap,
  createLunarSourceMapPlugin,
  compileLunarSourceTransaction,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getSourceMutationSteps,
  parseSourceHtml,
} from '../../runtime/source/index';
import { collectSourceSubtreeKeys } from '@mache-hangar/lunar-editor-core/source/scoped-projection';
import {
  createLunarReviewActionTransaction,
  getReviewOperationSteps,
} from '../../plugins/review/index';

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

function createInlineState(html: string) {
  const sourceDocument = parseSourceHtml(html);
  const findElementKey = (tagName: string) =>
    Array.from(sourceDocument.nodes.values()).find(
      (node) => node.kind === 'element' && node.tagName === tagName
    )!.key;
  const doc = lunarSchema.node('doc', undefined, [
    lunarSchema.node(
      'paragraph',
      {
        htmlAttrs: { id: 'line' },
        sourceKey: findElementKey('p'),
      },
      [
        lunarSchema.text('A'),
        lunarSchema.node(
          'review_del',
          {
            htmlAttrs: { 'data-x': 'old' },
            sourceKey: findElementKey('del'),
          },
          [lunarSchema.text('old')]
        ),
        lunarSchema.node(
          'review_add',
          {
            htmlAttrs: { 'data-x': 'new' },
            sourceKey: findElementKey('add'),
          },
          [lunarSchema.text('new')]
        ),
        lunarSchema.text(' tail'),
      ]
    ),
  ]);
  const sourceMap = createLunarSourceMap(sourceDocument, doc, {
    diagnostics: [],
    findPositions: [],
    references: [],
  });
  return EditorState.create({
    doc,
    plugins: [
      createLunarSourceMapPlugin({ document: sourceDocument, sourceMap }),
      history(),
    ],
  });
}

function createReviewTransaction(
  state: EditorState,
  action: 'accept' | 'reject',
  tag: 'add' | 'del',
  operationId: string
) {
  const range = getLunarReviewRanges(state.doc).find(
    (candidate) => candidate.tag === tag
  )!;
  return createLunarReviewActionTransaction(
    state,
    { ...range, action },
    { action, operationId, tag }
  )!;
}

function applyReview(
  state: EditorState,
  action: 'accept' | 'reject',
  tag: 'add' | 'del',
  operationId: string
) {
  const transaction = createReviewTransaction(state, action, tag, operationId);
  const prepared = compileLunarSourceTransaction(state, transaction);
  return {
    state: state.apply(prepared),
    transaction: prepared,
  };
}

function runHistoryCommand(state: EditorState, command: typeof undo) {
  let nextState: EditorState | undefined;
  const handled = command(state, (transaction) => {
    nextState = state.apply(compileLunarSourceTransaction(state, transaction));
  });
  expect(handled).toBe(true);
  expect(nextState).toBeDefined();
  return nextState!;
}

describe('source-aware review resolution', () => {
  const pairedHtml =
    "<p id='line'>A <del data-x='old'>old</del><add data-x=\"new\">new</add> tail</p>";

  it.each(['accept', 'reject'] as const)(
    'cleans detached review wrappers and removed text on %s, and restores exact nodes through history',
    (action) => {
      let state = createInlineState(pairedHtml);
      const original = getLunarSourceState(state)!.document;
      state = applyReview(state, action, 'add', `cleanup-${action}`).state;
      const cleaned = getLunarSourceState(state)!.document;
      expect(new Set(cleaned.nodes.keys())).toEqual(
        collectSourceSubtreeKeys(cleaned, [cleaned.rootKey])
      );
      for (const node of original.nodes.values()) {
        if (
          (node.kind === 'element' && ['add', 'del'].includes(node.tagName)) ||
          (node.kind === 'text' && node.value === (action === 'accept' ? 'old' : 'new'))
        ) {
          expect(cleaned.nodes.has(node.key)).toBe(false);
        }
      }

      state = runHistoryCommand(state, undo);
      expect(getLunarSourceSnapshot(state)?.html).toBe(pairedHtml);
      expect(new Map(getLunarSourceState(state)!.document.nodes)).toEqual(new Map(original.nodes));
      state = runHistoryCommand(state, redo);
      expect(new Map(getLunarSourceState(state)!.document.nodes)).toEqual(new Map(cleaned.nodes));
      expect(getLunarSourceSnapshot(state)).toMatchObject({
        status: 'synchronized',
        html: `<p id='line'>A ${action === 'accept' ? 'new' : 'old'} tail</p>`,
      });
    }
  );

  it('accepts a paired inline change with explicit remove and unwrap source targets', () => {
    const result = applyReview(
      createInlineState(pairedHtml),
      'accept',
      'del',
      'review-accept'
    );
    const reviewStep = getReviewOperationSteps(result.transaction)[0];
    const sourceStep = getSourceMutationSteps(result.transaction.steps)[0];

    expect(getLunarSourceSnapshot(result.state)?.diagnostics).toEqual([]);
    expect(getLunarSourceSnapshot(result.state)).toMatchObject({
      status: 'synchronized',
      html: "<p id='line'>A new tail</p>",
    });
    expect(result.state.doc.textContent).toBe('A new tail');
    expect(reviewStep.sourceTargets.map(({ mode }) => mode)).toEqual([
      'unwrap',
      'remove',
    ]);
    expect(sourceStep.forward.operationId).toBe('review-accept');
    expect(reviewStep.operation.operationId).toBe(
      sourceStep.forward.operationId
    );
  });

  it('rejects a paired inline change without rebuilding the surrounding source element', () => {
    const result = applyReview(
      createInlineState(pairedHtml),
      'reject',
      'add',
      'review-reject'
    );

    expect(getLunarSourceSnapshot(result.state)).toMatchObject({
      status: 'synchronized',
      html: "<p id='line'>A old tail</p>",
    });
    expect(result.state.doc.textContent).toBe('A old tail');
    expect(
      getReviewOperationSteps(result.transaction)[0].sourceTargets.map(
        ({ mode }) => mode
      )
    ).toEqual(['remove', 'unwrap']);
  });

  it('unwraps an accepted block review directly in the source tree', () => {
    const html =
      '<add class=\'review-change--block\'><p data-x = "1">New</p></add><p>Keep</p>';
    const result = applyReview(
      createState(html),
      'accept',
      'add',
      'review-block'
    );

    expect(result.state.doc.textContent).toBe('NewKeep');
    expect(getLunarSourceSnapshot(result.state)).toMatchObject({
      status: 'synchronized',
      html: '<p data-x = "1">New</p><p>Keep</p>',
    });
  });

  it('undoes and redoes the review document and source mutation together', () => {
    let state = applyReview(
      createInlineState(pairedHtml),
      'accept',
      'add',
      'review-history'
    ).state;
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<p id='line'>A new tail</p>"
    );
    expect(state.doc.textContent).toBe('A new tail');

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(pairedHtml);
    expect(state.doc.textContent).toBe('Aoldnew tail');

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<p id='line'>A new tail</p>"
    );
    expect(state.doc.textContent).toBe('A new tail');
  });
});
