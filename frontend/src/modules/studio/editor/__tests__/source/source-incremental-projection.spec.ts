// @ts-nocheck
// Preserve real npm behavior while making readonly CJS exports observable by
// the existing projection-size spy; production module resolution is unchanged.
jest.mock('@mache-hangar/lunar-editor-core/schema/projection', () => ({
  __esModule: true,
  ...jest.requireActual('@mache-hangar/lunar-editor-core/schema/projection'),
}));

import {
  Fragment,
  closeHistory,
  history,
  redo,
  undo,
  EditorState,
} from '@mache-hangar/lunar-editor-core/pm';
import {
  lunarSchema,
  projectLunarHtml,
  projectLunarSourceDocument,
} from '../../runtime/schema/index';
import * as projectionApi from '@mache-hangar/lunar-editor-core/schema/projection';
import {
  compileLunarSourceTransaction,
  compileSourceRangeFallback,
  createLunarSourceMapPlugin,
  getLunarSourceElementRanges,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getLunarSourceTextSpans,
  getLunarSourceTextSpansInRange,
  getSourceMutationSteps,
} from '../../runtime/source/index';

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

function textPosition(state, text, offset = 0) {
  let result;
  state.doc.descendants((node, position) => {
    if (node.isText && node.text.includes(text))
      result = position + node.text.indexOf(text) + offset;
  });
  expect(result).toBeDefined();
  return result;
}

function apply(state, transaction, rangeOnly = false) {
  const source = getLunarSourceState(state);
  const compiled = rangeOnly
    ? compileSourceRangeFallback(transaction, source.document, source.sourceMap)
    : undefined;
  if (compiled) expect(compiled.kind).toBe('compiled');
  const prepared = compiled
    ? compiled.transaction
    : compileLunarSourceTransaction(state, transaction);
  const next = state.apply(prepared);
  expect(getLunarSourceState(next).status).toBe('synchronized');
  return {
    state: next,
    sourceMap: getSourceMutationSteps(prepared.steps)[0].sourceMap,
  };
}

function assertProjection(state) {
  const source = getLunarSourceState(state);
  const full = projectLunarSourceDocument(source.document);
  expect(state.doc.eq(full.doc)).toBe(true);
  expect(getLunarSourceElementRanges(source.sourceMap)).toEqual(
    full.sourceMap.elements
  );
  // Empty anchors are deliberately retained for subsequent input; the parser
  // omits empty DOM text nodes when producing a fresh reference projection.
  const nonEmpty = (spans) => spans.filter((span) => span.pmFrom !== span.pmTo);
  expect(nonEmpty(getLunarSourceTextSpans(source.sourceMap))).toEqual(
    nonEmpty(getLunarSourceTextSpans(full.sourceMap))
  );
  return full;
}

function assertIndexedQueries(state) {
  const map = getLunarSourceState(state).sourceMap;
  const all = getLunarSourceTextSpans(map);
  for (let from = 0; from <= state.doc.content.size; from += 3) {
    expect(getLunarSourceTextSpansInRange(map, from, from + 2)).toEqual(
      all.filter((span) => span.pmFrom <= from + 2 && span.pmTo >= from)
    );
  }
}

function runHistory(state, command) {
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
      const projected = original(document, schema);
      sizes.push(projected.sourceMap.elements.length);
      return projected;
    });
  try {
    return { value: run(), sizes };
  } finally {
    spy.mockRestore();
  }
}

describe('incremental source projection', () => {
  it.each([100, 1000, 10000])(
    'projects one source-only paragraph inside %i nested siblings',
    (count) => {
      let state = createState(
        `<section>${Array.from(
          { length: count },
          (_, i) => `<p id="p-${i}">A<!--keep-->Beta ${i}</p>`
        ).join('')}</section>`
      );
      const base = getLunarSourceState(state).sourceMap;
      const position = textPosition(state, `Beta ${count - 1}`, 2);
      const { value, sizes } = observeProjection(() =>
        apply(state, state.tr.insertText('X', position))
      );
      state = value.state;
      expect(sizes.length).toBeGreaterThan(0);
      expect(Math.max(...sizes)).toBeLessThanOrEqual(2); // section + edited paragraph
      expect(value.sourceMap.elements).toBe(base.elements);
      expect(value.sourceMap.textSpans).toBe(base.textSpans);
      expect(value.sourceMap.subtreeReplacements).toHaveLength(1);
      expect(value.sourceMap.subtreeReplacements[0].elements).toHaveLength(1);
      expect(getLunarSourceSnapshot(state).html).toContain(
        `A<!--keep-->BeXta ${count - 1}`
      );
      assertProjection(state);
    }
  );

  it.each([100, 1000, 10000])(
    'joins two paragraphs without projecting %i untouched nested siblings',
    (count) => {
      let state = createState(
        `<section>${Array.from(
          { length: count },
          (_, i) => `<p id="p-${i}">Text ${i}</p>`
        ).join('')}</section>`
      );
      const base = getLunarSourceState(state).sourceMap;
      const boundary = 1 + state.doc.firstChild.child(0).nodeSize;
      const { value, sizes } = observeProjection(() =>
        apply(state, closeHistory(state.tr.join(boundary)))
      );
      state = value.state;
      expect(Math.max(...sizes)).toBeLessThanOrEqual(2);
      expect(value.sourceMap.elements).toBe(base.elements);
      expect(value.sourceMap.textSpans).toBe(base.textSpans);
      expect(value.sourceMap.subtreeReplacements).toHaveLength(1);
      expect(value.sourceMap.subtreeReplacements[0].elements).toHaveLength(1);
      expect(state.doc.firstChild.childCount).toBe(count - 1);
      assertProjection(state);
    }
  );

  it.each([
    '<p>A<!--keep-->Beta</p><p>Keep</p>',
    '<p>A<add>Beta</add> tail</p><p>Keep</p>',
    '<ul><li>A<!--keep-->Beta</li><li>Keep</li></ul>',
    '<table><tbody><tr><td>A<!--keep-->Beta</td><td>Keep</td></tr></tbody></table>',
    '<p>A&nbsp;<!--keep-->Beta tail</p><p>Keep</p>',
  ])('keeps parsing context, exact spans and history for %s', (html) => {
    let state = createState(html);
    const position = textPosition(state, 'Beta', 2);
    const before = getLunarSourceState(state).sourceMap;
    state = apply(
      state,
      closeHistory(state.tr.insertText('X', position)),
      true
    ).state;
    expect(getLunarSourceState(state).sourceMap.elements).toBe(before.elements);
    expect(getLunarSourceSnapshot(state).html).toBe(
      html.replace('Beta', 'BeXta')
    );
    assertProjection(state);
    assertIndexedQueries(state);
    state = runHistory(state, undo);
    expect(getLunarSourceSnapshot(state).html).toBe(html);
    state = runHistory(state, redo);
    expect(getLunarSourceSnapshot(state).html).toBe(
      html.replace('Beta', 'BeXta')
    );
  });

  it('keeps empty text anchors inside a review wrapper through deletion and re-entry', () => {
    let state = createState(
      '<p>A<add>Beta</add> tail<!--keep--></p><p>Keep</p>'
    );
    const from = textPosition(state, 'Beta');
    state = apply(
      state,
      closeHistory(state.tr.delete(from, from + 4)),
      true
    ).state;
    const empty = getLunarSourceTextSpans(
      getLunarSourceState(state).sourceMap
    ).find((span) => span.exact && span.pmFrom === span.pmTo);
    expect(empty).toBeDefined();
    state = apply(
      state,
      closeHistory(state.tr.insertText('New', empty.pmFrom)),
      true
    ).state;
    expect(getLunarSourceSnapshot(state).html).toBe(
      '<p>A<add>New</add> tail<!--keep--></p><p>Keep</p>'
    );
    assertProjection(state);
    state = runHistory(state, undo);
    state = runHistory(state, undo);
    expect(getLunarSourceSnapshot(state).html).toContain('<add>Beta</add>');
  });

  it('falls back to a complete check for text with no source-backed block', () => {
    let state = createState('<span>Beta</span>');
    const position = textPosition(state, 'Beta', 2);
    const { value, sizes } = observeProjection(() =>
      apply(state, state.tr.insertText('X', position), true)
    );
    state = value.state;
    expect(sizes).toHaveLength(1);
    expect(value.sourceMap.subtreeReplacements).toEqual([]);
    expect(getLunarSourceSnapshot(state).html).toBe('<span>BeXta</span>');
    assertProjection(state);
  });

  it('rejects a text edit when whitespace normalization would change content outside the replacement', () => {
    const state = createState('<p>A&nbsp;<!--keep-->Beta  tail</p><p>Keep</p>');
    const source = getLunarSourceState(state);
    const result = compileSourceRangeFallback(
      state.tr.insertText('X', textPosition(state, 'Beta', 2)),
      source.document,
      source.sourceMap
    );
    expect(result.kind).toBe('unsupported');
    expect(result.code).toBe('source-projection-mismatch');
    expect(getSourceMutationSteps(result.transaction.steps)).toHaveLength(0);
    expect(getLunarSourceState(state)).toBe(source);
  });

  it('compacts mixed text and structural edits while preserving distant positions and undo/redo', () => {
    let state = createState(
      '<section><p>A<!--keep-->Beta</p><p>Gamma Delta</p><p>Keep</p></section>'
    );
    let compacted = false;
    for (let index = 0; index < 72; index++) {
      const previousOverlays =
        getLunarSourceState(state).sourceMap.subtreeReplacements.length;
      let transaction;
      if (index % 3 === 0) {
        transaction = state.tr.insertText('X', textPosition(state, 'Beta'));
      } else if (index % 3 === 1) {
        transaction = state.tr.split(textPosition(state, 'Gamma', 3));
      } else {
        transaction = state.tr.join(textPosition(state, 'ma Delta') - 1);
      }
      state = apply(state, closeHistory(transaction)).state;
      if (
        getLunarSourceState(state).sourceMap.subtreeReplacements.length <
        previousOverlays
      )
        compacted = true;
      assertProjection(state);
      assertIndexedQueries(state);
    }
    expect(compacted).toBe(true);
    state = runHistory(state, undo);
    state = runHistory(state, redo);
    const tail = textPosition(state, 'Keep', 4);
    state = apply(state, state.tr.insertText('!', tail)).state;
    assertProjection(state);
    expect(getLunarSourceSnapshot(state).html).toContain('<p>Keep!</p>');
  });

  it('supports pasted blocks and cross-block deletion with an existing text overlay', () => {
    let state = createState(
      '<section><p>A<!--keep-->Beta</p><p id="second">Second</p><p>Last</p></section>'
    );
    state = apply(
      state,
      state.tr.insertText('X', textPosition(state, 'Beta', 2))
    ).state;
    const insertAt = textPosition(state, 'Second') - 1;
    state = apply(
      state,
      closeHistory(
        state.tr.insert(
          insertAt,
          Fragment.fromArray([
            lunarSchema.node('paragraph', undefined, [
              lunarSchema.text('Pasted'),
            ]),
          ])
        )
      )
    ).state;
    assertProjection(state);
    state = apply(
      state,
      closeHistory(
        state.tr.delete(
          textPosition(state, 'Second', 3),
          textPosition(state, 'Last', 2)
        )
      )
    ).state;
    assertProjection(state);
    expect(getLunarSourceSnapshot(state).html).toContain('A<!--keep-->BeXta');
    expect(getLunarSourceSnapshot(state).html).toContain(
      '<p id="second">Secst</p>'
    );
    state = runHistory(state, undo);
    state = runHistory(state, redo);
  });
});
