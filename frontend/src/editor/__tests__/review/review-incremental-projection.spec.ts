// @ts-nocheck
import {
  closeHistory,
  history,
  redo,
  undo,
  EditorState,
} from '@mache-hangar/lunar-editor-core/pm';
import { getLunarReviewRanges } from '../../plugins/decorations/index';
import {
  projectLunarHtml,
  projectLunarSourceDocument,
} from '../../runtime/schema/index';
// Review uses the App's schema-aware wrapper around the published core.
import * as projectionApi from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  compileSourceReviewTransaction,
  createLunarSourceMapPlugin,
  getLunarSourceElementRanges,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getLunarSourceTextSpans,
  getLunarSourceTextSpansInRange,
  getSourceMutationSteps,
} from '../../runtime/source/index';
import {
  createLunarReviewActionTransaction,
  getReviewOperationSteps,
} from '../../plugins/review/index';

function createState(html) {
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

function reviewTransaction(state, action, tag = 'add') {
  const range = getLunarReviewRanges(state.doc).find(
    (range) => range.tag === tag
  );
  expect(range).toBeDefined();
  return createLunarReviewActionTransaction(
    state,
    { ...range, action },
    {
      action,
      tag,
      operationId: `review-${getLunarSourceState(state).document.revision}`,
    }
  );
}

function applyReview(state, action, tag = 'add') {
  const transaction = compileLunarSourceTransaction(
    state,
    reviewTransaction(state, action, tag)
  );
  const step = getSourceMutationSteps(transaction.steps)[0];
  expect(step).toBeDefined();
  const next = state.apply(transaction);
  expect(getLunarSourceState(next).status).toBe('synchronized');
  return { state: next, map: step.sourceMap, transaction };
}

function assertProjection(state) {
  const source = getLunarSourceState(state);
  const reference = projectLunarSourceDocument(source.document);
  expect(state.doc.eq(reference.doc)).toBe(true);
  expect(getLunarSourceElementRanges(source.sourceMap)).toEqual(
    reference.sourceMap.elements
  );
  const nonEmpty = (spans) => spans.filter((span) => span.pmFrom !== span.pmTo);
  expect(nonEmpty(getLunarSourceTextSpans(source.sourceMap))).toEqual(
    nonEmpty(getLunarSourceTextSpans(reference.sourceMap))
  );
  const all = getLunarSourceTextSpans(source.sourceMap);
  for (let from = 0; from < Math.min(state.doc.content.size, 100); from += 7) {
    expect(
      getLunarSourceTextSpansInRange(source.sourceMap, from, from + 3)
    ).toEqual(
      all.filter((span) => span.pmFrom <= from + 3 && span.pmTo >= from)
    );
  }
}

function historyCommand(state, command) {
  let next;
  expect(
    command(state, (transaction) => {
      next = state.apply(compileLunarSourceTransaction(state, transaction));
    })
  ).toBe(true);
  expect(getLunarSourceState(next).status).toBe('synchronized');
  assertProjection(next);
  return next;
}

function observeProjection(run) {
  const original = projectionApi.projectLunarSourceDocument;
  const sizes = [];
  const spy = jest
    .spyOn(projectionApi, 'projectLunarSourceDocument')
    .mockImplementation((document, schema) => {
      const value = original(document, schema);
      sizes.push(value.sourceMap.elements.length);
      return value;
    });
  try {
    return { value: run(), sizes };
  } finally {
    spy.mockRestore();
  }
}

function textPosition(state, text, offset = 0) {
  let found;
  state.doc.descendants((node, position) => {
    if (node.isText && node.text.includes(text))
      found = position + node.text.indexOf(text) + offset;
  });
  expect(found).toBeDefined();
  return found;
}

function disjointReviewTransaction(state) {
  const ranges = getLunarReviewRanges(state.doc);
  const targets = ranges.map((range) => ({
    sourceKey: range.sourceKey,
    mode: range.tag === 'add' ? 'unwrap' : 'remove',
  }));
  const transaction = state.tr;
  [...ranges].reverse().forEach((range) => {
    if (range.tag === 'add')
      transaction.replaceWith(
        range.from,
        range.to,
        state.doc.nodeAt(range.from).content
      );
    else transaction.delete(range.from, range.to);
  });
  return { transaction, targets };
}

describe('incremental Review projection', () => {
  for (const action of ['accept', 'reject']) {
    it.each([100, 1000, 10000])(
      `${action}s an inline pair without projecting %i unrelated paragraphs`,
      (count) => {
        const unchanged = Array.from(
          { length: count },
          (_, i) => `<p id="p-${i}">Text ${i}</p>`
        ).join('');
        let state = createState(
          `<section>${unchanged}<p id='review'>A<!--keep--><del>Old</del><add>New</add> tail</p></section>`
        );
        const base = getLunarSourceState(state).sourceMap;
        const { value, sizes } = observeProjection(() =>
          applyReview(state, action)
        );
        state = value.state;
        expect(sizes).toHaveLength(1);
        expect(sizes[0]).toBe(2); // section context + changed paragraph
        expect(value.map.elements).toBe(base.elements);
        expect(value.map.textSpans).toBe(base.textSpans);
        expect(value.map.subtreeReplacements).toHaveLength(1);
        expect(value.map.subtreeReplacements[0].elements).toHaveLength(1);
        expect(getLunarSourceSnapshot(state).html).toBe(
          `<section>${unchanged}<p id='review'>A<!--keep-->${
            action === 'accept' ? 'New' : 'Old'
          } tail</p></section>`
        );
        assertProjection(state);
      }
    );

    it.each([100, 1000, 10000])(
      `${action}s a block change without projecting %i unrelated paragraphs`,
      (count) => {
        const unchanged = Array.from(
          { length: count },
          (_, i) => `<p id="p-${i}">Text ${i}</p>`
        ).join('');
        let state = createState(
          `<section>${unchanged}<add><p data-x = '1'>New&nbsp;law<!--keep--></p></add></section>`
        );
        const base = getLunarSourceState(state).sourceMap;
        const { value, sizes } = observeProjection(() =>
          applyReview(state, action)
        );
        state = value.state;
        expect(sizes).toHaveLength(1);
        expect(sizes[0]).toBe(action === 'accept' ? 2 : 1);
        expect(value.map.elements).toBe(base.elements);
        expect(value.map.textSpans).toBe(base.textSpans);
        expect(value.map.subtreeReplacements).toHaveLength(1);
        expect(getLunarSourceSnapshot(state).html).toBe(
          `<section>${unchanged}${
            action === 'accept'
              ? "<p data-x = '1'>New&nbsp;law<!--keep--></p>"
              : ''
          }</section>`
        );
        assertProjection(state);
      }
    );
  }

  it.each(['accept', 'reject'])(
    'resolves adjacent root-level block pairs and preserves source-only siblings (%s)',
    (action) => {
      const html =
        "<del><p>Old</p></del><!--between--><add><p data-x = '1'>New</p></add><p>Tail</p>";
      let state = createState(html);
      const base = getLunarSourceState(state).sourceMap;
      const result = applyReview(state, action);
      state = result.state;
      expect(result.map.elements).toBe(base.elements);
      const expected =
        action === 'accept'
          ? "<!--between--><p data-x = '1'>New</p><p>Tail</p>"
          : '<p>Old</p><!--between--><p>Tail</p>';
      expect(getLunarSourceSnapshot(state).html).toBe(expected);
      assertProjection(state);
      state = historyCommand(state, undo);
      expect(getLunarSourceSnapshot(state).html).toBe(html);
      state = historyCommand(state, redo);
      expect(getLunarSourceSnapshot(state).html).toBe(expected);
    }
  );

  it.each([
    '<ul><li>Head <del>Old</del><add>New</add><!--keep--></li><li>Keep</li></ul>',
    '<table><tbody><tr><td>Head <del>Old</del><add>New</add><!--keep--></td><td>Keep</td></tr></tbody></table>',
    '<ul><li><p>Head <del>Old</del><add>New</add><!--keep--></p></li><li>Keep</li></ul>',
  ])(
    'preserves list/table parser context, source spelling and history for %s',
    (html) => {
      let state = createState(html);
      const base = getLunarSourceState(state).sourceMap;
      const result = applyReview(state, 'accept');
      state = result.state;
      expect(result.map.elements).toBe(base.elements);
      expect(result.map.subtreeReplacements.length).toBeGreaterThan(0);
      expect(getLunarSourceSnapshot(state).html).toBe(
        html.replace('<del>Old</del><add>New</add>', 'New')
      );
      assertProjection(state);
      state = historyCommand(state, undo);
      expect(getLunarSourceSnapshot(state).html).toBe(html);
      state = historyCommand(state, redo);
      assertProjection(state);
    }
  );

  it('removes the only root block and retains correct empty-document history', () => {
    const html = '<del><p>Old</p></del>';
    let state = createState(html);
    state = applyReview(state, 'accept', 'del').state;
    expect(getLunarSourceSnapshot(state).html).toBe('');
    expect(
      getLunarSourceElementRanges(getLunarSourceState(state).sourceMap)
    ).toEqual([]);
    assertProjection(state);
    state = historyCommand(state, undo);
    expect(getLunarSourceSnapshot(state).html).toBe(html);
    state = historyCommand(state, redo);
    expect(getLunarSourceSnapshot(state).html).toBe('');
  });

  it('resolves disjoint paragraph targets with one mapping pass and two local projections', () => {
    let state = createState(
      '<section><p>A<add>One</add></p><p>Keep</p><p>B<del>Two</del></p><p>Tail</p></section>'
    );
    const base = getLunarSourceState(state).sourceMap;
    // Build both changes on one transaction from the end, as a batch caller can.
    const { transaction: tr, targets } = disjointReviewTransaction(state);
    const source = getLunarSourceState(state);
    const { value: result, sizes } = observeProjection(() =>
      compileSourceReviewTransaction(
        tr,
        source.document,
        source.sourceMap,
        'batch',
        targets
      )
    );
    expect(result.kind).toBe('compiled');
    state = state.apply(result.transaction);
    const map = getLunarSourceState(state).sourceMap;
    expect(sizes).toEqual([2, 2]);
    expect(map.elements).toBe(base.elements);
    expect(map.subtreeReplacements).toHaveLength(2);
    expect(map.positionMaps).toHaveLength(2); // the two PM operations, appended once
    expect(getLunarSourceSnapshot(state).html).toBe(
      '<section><p>AOne</p><p>Keep</p><p>B</p><p>Tail</p></section>'
    );
    assertProjection(state);
  });

  it('mixes SourceUnit, source-range and Review overlays without drifting distant text positions', () => {
    let state = createState(
      '<section><p>Start</p><p>A<!--keep-->Beta</p><p><add>New</add></p><p>Tail</p></section>'
    );
    const base = getLunarSourceState(state).sourceMap;
    for (const text of ['Start', 'Beta']) {
      state = state.apply(
        compileLunarSourceTransaction(
          state,
          closeHistory(state.tr.insertText('X', textPosition(state, text, 1)))
        )
      );
    }
    const result = applyReview(state, 'accept');
    state = result.state;
    expect(result.map.elements).toBe(base.elements);
    expect(result.map.subtreeReplacements).toHaveLength(3);
    assertProjection(state);
    state = state.apply(
      compileLunarSourceTransaction(
        state,
        state.tr.insertText('!', textPosition(state, 'Tail', 4))
      )
    );
    expect(getLunarSourceSnapshot(state).html).toContain('<p>Tail!</p>');
    assertProjection(state);
    state = historyCommand(state, undo);
    state = historyCommand(state, redo);
  });

  it('compacts 70 Review overlays and preserves source, maps and undo/redo', () => {
    const html = `<section>${Array.from(
      { length: 70 },
      (_, i) => `<p id="p-${i}"><add>New ${i}</add><!--keep--></p>`
    ).join('')}<p>Tail</p></section>`;
    let state = createState(html);
    let compacted = false;
    for (let i = 0; i < 70; i++) {
      const previous =
        getLunarSourceState(state).sourceMap.subtreeReplacements.length;
      state = applyReview(state, i % 2 ? 'reject' : 'accept').state;
      if (
        getLunarSourceState(state).sourceMap.subtreeReplacements.length <
        previous
      )
        compacted = true;
      assertProjection(state);
    }
    expect(compacted).toBe(true);
    expect(getLunarReviewRanges(state.doc)).toEqual([]);
    state = historyCommand(state, undo);
    expect(getLunarReviewRanges(state.doc)).toHaveLength(1);
    state = historyCommand(state, redo);
    expect(getLunarReviewRanges(state.doc)).toEqual([]);
  });

  it('rejects an unrelated edit outside the review scope without appending a partial source step', () => {
    const state = createState('<p>A<add>New</add></p><p>Unrelated</p>');
    const source = getLunarSourceState(state);
    const tr = reviewTransaction(state, 'accept');
    const targets = getReviewOperationSteps(tr)[0].sourceTargets;
    tr.insertText('!', tr.doc.content.size - 1);
    const length = tr.steps.length;
    const result = compileSourceReviewTransaction(
      tr,
      source.document,
      source.sourceMap,
      'invalid',
      targets
    );
    expect(result.kind).toBe('unsupported');
    expect(result.code).toBe('review-source-projection-mismatch');
    expect(tr.steps).toHaveLength(length);
    expect(getSourceMutationSteps(tr.steps)).toEqual([]);
    expect(getLunarSourceState(state)).toBe(source);
  });

  it('compacts between two scopes in one batch without applying position maps twice', () => {
    let state = createState(
      '<section><p>Start</p><p>A<add>One</add></p><p>Keep</p><p>B<del>Two</del></p><p>Tail</p></section>'
    );
    for (let index = 0; index < 63; index++) {
      state = state.apply(
        compileLunarSourceTransaction(
          state,
          state.tr.insertText('X', state.doc.resolve(2).end())
        )
      );
    }
    const source = getLunarSourceState(state);
    expect(source.sourceMap.subtreeReplacements).toHaveLength(63);
    const { transaction, targets } = disjointReviewTransaction(state);
    const result = compileSourceReviewTransaction(
      transaction,
      source.document,
      source.sourceMap,
      'compaction-batch',
      targets
    );
    expect(result.kind).toBe('compiled');
    state = state.apply(result.transaction);
    expect(
      getLunarSourceState(state).sourceMap.subtreeReplacements
    ).toHaveLength(1);
    assertProjection(state);
    state = historyCommand(state, undo);
    state = historyCommand(state, redo);
    assertProjection(state);
  });

  it('uses the complete check when a supplied source range is outside the PM document', () => {
    let state = createState('<p>A<add>New</add></p><p>Keep</p>');
    const source = getLunarSourceState(state);
    const transaction = reviewTransaction(state, 'accept');
    const targets = getReviewOperationSteps(transaction)[0].sourceTargets;
    const invalidMap = {
      ...source.sourceMap,
      elements: source.sourceMap.elements.map((range) =>
        targets.some((target) => target.sourceKey === range.sourceKey)
          ? { ...range, pmFrom: 1000, pmTo: 1005 }
          : range
      ),
    };
    const result = compileSourceReviewTransaction(
      transaction,
      source.document,
      invalidMap,
      'invalid-range',
      targets
    );
    expect(result.kind).toBe('compiled');
    expect(
      getSourceMutationSteps(result.transaction.steps)[0].sourceMap
        .subtreeReplacements
    ).toEqual([]);
    state = state.apply(result.transaction);
    assertProjection(state);
  });

  it('rejects duplicate and missing review targets atomically', () => {
    const state = createState('<p>A<add>New</add></p><p>Keep</p>');
    const source = getLunarSourceState(state);
    const tr = reviewTransaction(state, 'accept');
    const target = getReviewOperationSteps(tr)[0].sourceTargets[0];
    for (const targets of [
      [],
      [target, target],
      [{ sourceKey: 'missing', mode: 'remove' }],
    ]) {
      const result = compileSourceReviewTransaction(
        tr,
        source.document,
        source.sourceMap,
        'invalid',
        targets
      );
      expect(result.kind).toBe('unsupported');
      expect(getSourceMutationSteps(tr.steps)).toEqual([]);
    }
    expect(getLunarSourceState(state)).toBe(source);
  });

  it('keeps complete-parent normalization when removing a block between generated inline runs', () => {
    const html =
      '<ul><li>Left<del><p>Old</p></del>Right</li><li>Keep</li></ul>';
    let state = createState(html);
    const base = getLunarSourceState(state).sourceMap;
    const result = applyReview(state, 'accept', 'del');
    state = result.state;
    expect(result.map.elements).toBe(base.elements);
    expect(result.map.subtreeReplacements).toHaveLength(1);
    expect(getLunarSourceSnapshot(state).html).toBe(
      '<ul><li>LeftRight</li><li>Keep</li></ul>'
    );
    assertProjection(state);
    state = historyCommand(state, undo);
    expect(getLunarSourceSnapshot(state).html).toBe(html);
    state = historyCommand(state, redo);
    assertProjection(state);
  });

  it('retains the complete-check fallback when a root wrapper becomes unkeyed text', () => {
    let state = createState('<add>New</add><p>Keep</p>');
    const result = applyReview(state, 'accept');
    state = result.state;
    expect(result.map.subtreeReplacements).toEqual([]);
    expect(getLunarSourceSnapshot(state).html).toBe('New<p>Keep</p>');
    assertProjection(state);
    state = historyCommand(state, undo);
    expect(getLunarSourceSnapshot(state).html).toBe(
      '<add>New</add><p>Keep</p>'
    );
    state = historyCommand(state, redo);
    assertProjection(state);
  });
});
