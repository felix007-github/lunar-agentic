// @ts-nocheck
import { EditorState, Mapping } from '@mache-hangar/lunar-editor-core/pm';
import {
  lunarSchema,
  projectLunarHtml,
  serializeLunarHtml,
} from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createSourceDomProjection,
  createSourceTextPositionReferences,
  createLunarSourceMapPlugin,
  findSourceTextLocation,
  getLunarSourceState,
  getLunarSourceTextSpans,
  getLunarSourceTextSpansInRange,
  mapLunarSourceMap,
  parseSourceHtml,
  type SourceDocument,
  type SourceNode,
} from '../../runtime/source/index';

function findSourceNode(
  document: SourceDocument,
  predicate: (node: SourceNode) => boolean
) {
  const node = Array.from(document.nodes.values()).find(predicate);
  expect(node).toBeDefined();
  return node!;
}

function findSourceElement(document: SourceDocument, id: string) {
  return findSourceNode(
    document,
    (node) =>
      node.kind === 'element' &&
      node.attributes.some(
        (attribute) => attribute.name === 'id' && attribute.value === id
      )
  );
}

function findSourceText(document: SourceDocument, value: string) {
  return findSourceNode(
    document,
    (node) => node.kind === 'text' && node.value === value
  );
}

function findProjectedNode(doc, sourceKey: string) {
  let result;
  doc.descendants((node, position) => {
    if (node.attrs?.sourceKey === sourceKey) {
      result = { node, position };
      return false;
    }
  });
  expect(result).toBeDefined();
  return result!;
}

describe('Lunar ProseMirror source map', () => {
  it('keeps overlapping and boundary spans in indexed selection queries', () => {
    const projection = projectLunarHtml('<p>Text</p>');
    const sourceMap = {
      ...projection.sourceMap,
      textSpans: [
        {
          sourceKey: 'wide',
          sourceFrom: 0,
          sourceTo: 20,
          pmFrom: 1,
          pmTo: 21,
          exact: false,
        },
        {
          sourceKey: 'short',
          sourceFrom: 0,
          sourceTo: 2,
          pmFrom: 3,
          pmTo: 5,
          exact: true,
        },
        {
          sourceKey: 'boundary',
          sourceFrom: 0,
          sourceTo: 2,
          pmFrom: 21,
          pmTo: 23,
          exact: true,
        },
      ],
    };
    expect(
      getLunarSourceTextSpansInRange(sourceMap, 17, 19).map(
        (span) => span.sourceKey
      )
    ).toEqual(['wide']);
    expect(
      getLunarSourceTextSpansInRange(sourceMap, 21, 21).map(
        (span) => span.sourceKey
      )
    ).toEqual(['wide', 'boundary']);
    expect(getLunarSourceTextSpansInRange(sourceMap, 24, 25)).toEqual([]);
  });

  it('matches ProseMirror mapping across scattered insertions, replacements and deletions', () => {
    const projection = projectLunarHtml(
      '<p>Alpha Beta Gamma</p><p>Second paragraph</p><p>Last paragraph</p>'
    );
    let state = EditorState.create({ doc: projection.doc });
    const mapping = new Mapping();
    const positionMaps = [];
    for (let index = 0; index < 25; index++) {
      const position = 1 + ((index * 7) % 12);
      const tr =
        index % 3 === 0
          ? state.tr.insertText('XYZ', position)
          : index % 3 === 1
          ? state.tr.delete(position, position + 1)
          : state.tr.insertText('AB', position, position + 1);
      state = state.apply(tr);
      mapping.appendMapping(tr.mapping);
      tr.mapping.maps.forEach((step) =>
        positionMaps.push({ ranges: [...step.ranges] })
      );
      const expected = projection.sourceMap.textSpans
        .flatMap((span) => {
          const from = mapping.mapResult(span.pmFrom, 1);
          const to = mapping.mapResult(span.pmTo, -1);
          return to.pos < from.pos
            ? []
            : [
                {
                  ...span,
                  pmFrom: from.pos,
                  pmTo: to.pos,
                  exact:
                    span.exact &&
                    !from.deleted &&
                    !to.deleted &&
                    to.pos - from.pos === span.pmTo - span.pmFrom,
                },
              ];
        })
        .sort(
          (a, b) =>
            a.pmFrom - b.pmFrom ||
            a.pmTo - b.pmTo ||
            a.sourceFrom - b.sourceFrom
        );
      expect(
        getLunarSourceTextSpans({
          ...projection.sourceMap,
          positionMaps: [...positionMaps],
        })
      ).toEqual(expected);
    }
  });

  it('finds the same selection spans after repeated edits, replacements and map compaction', () => {
    const projection = projectLunarHtml(
      '<section><p>Alpha   Beta</p><p>Second <b>bold</b> tail</p><p>Last</p></section>'
    );
    let state = EditorState.create({
      doc: projection.doc,
      plugins: [
        createLunarSourceMapPlugin({
          document: projection.sourceDocument,
          sourceMap: projection.sourceMap,
        }),
      ],
    });
    for (let index = 0; index < 70; index++) {
      const transaction =
        index % 2 === 0 ? state.tr.insertText('XY', 3) : state.tr.delete(3, 5);
      state = state.apply(compileLunarSourceTransaction(state, transaction));
      const sourceMap = getLunarSourceState(state)!.sourceMap;
      const all = getLunarSourceTextSpans(sourceMap);
      for (let from = 0; from <= state.doc.content.size; from++) {
        const to = Math.min(from + (index % 8), state.doc.content.size);
        expect(getLunarSourceTextSpansInRange(sourceMap, from, to)).toEqual(
          all.filter((span) => span.pmFrom <= to && span.pmTo >= from)
        );
      }
    }
  });

  it('does not pass per-whitespace positions into the ProseMirror DOM parser', () => {
    const sourceDocument = parseSourceHtml(`<p>${'word '.repeat(500)}</p>`);
    const domProjection = createSourceDomProjection(sourceDocument);
    const positions = createSourceTextPositionReferences(
      sourceDocument,
      domProjection.textBindings
    );

    expect(positions.references).toHaveLength(
      domProjection.textBindings.length
    );
    expect(positions.findPositions).toHaveLength(0);
  });

  it('projects element source keys without serializing internal identity', () => {
    const html =
      '<section id="law"><p id="line" data-kind="body">Text</p></section>';
    const projection = projectLunarHtml(html);
    const section = findSourceElement(projection.sourceDocument, 'law');
    const paragraph = findSourceElement(projection.sourceDocument, 'line');

    const projectedSection = findProjectedNode(projection.doc, section.key);
    const projectedParagraph = findProjectedNode(projection.doc, paragraph.key);
    expect(projectedSection.node.type.name).toBe('preserved_section');
    expect(projectedParagraph.node.type.name).toBe('paragraph');
    expect(projectedParagraph.node.attrs.htmlAttrs).toEqual({
      id: 'line',
      'data-kind': 'body',
    });

    const serialized = serializeLunarHtml(projection.doc);
    expect(serialized).not.toContain('data-lunar-source');
    expect(serialized).toBe(html);
  });

  it('does not consume a user attribute that matches the temporary source prefix', () => {
    const html = '<p data-lunar-source-ref="user-value">Text</p>';
    const projection = projectLunarHtml(html);
    const paragraph = projection.doc.firstChild!;

    expect(paragraph.attrs.htmlAttrs['data-lunar-source-ref']).toBe(
      'user-value'
    );
    expect(serializeLunarHtml(projection.doc)).toBe(html);
  });

  it('keeps direct list-item text mapped after the generated paragraph wrapper', () => {
    const html =
      '<ol id="list"><li id="item">Alpha <b id="bold">Beta</b></li></ol>';
    const projection = projectLunarHtml(html);
    const listItem = findSourceElement(projection.sourceDocument, 'item');
    const alpha = findSourceText(projection.sourceDocument, 'Alpha ');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const projectedItem = findProjectedNode(projection.doc, listItem.key);

    expect(projectedItem.node.firstChild?.type.name).toBe('paragraph');
    expect(projectedItem.node.firstChild?.attrs.sourceKey).toBeNull();

    const alphaSpans = projection.sourceMap.textSpans.filter(
      (span) => span.sourceKey === alpha.key
    );
    const betaSpans = projection.sourceMap.textSpans.filter(
      (span) => span.sourceKey === beta.key
    );
    expect(alphaSpans.length).toBeGreaterThan(0);
    expect(betaSpans.length).toBeGreaterThan(0);
    expect(alphaSpans.every((span) => span.exact)).toBe(true);
    expect(betaSpans.every((span) => span.exact)).toBe(true);

    const betaLocation = findSourceTextLocation(
      projection.sourceMap,
      betaSpans[0].pmFrom + 1
    );
    expect(betaLocation).toMatchObject({
      sourceKey: beta.key,
      sourceOffset: 1,
      exact: true,
    });
  });

  it('marks collapsed whitespace as non-exact instead of guessing an offset', () => {
    const projection = projectLunarHtml('<p>A   B</p>');
    const text = findSourceText(projection.sourceDocument, 'A   B');
    const whitespaceSpan = projection.sourceMap.textSpans.find(
      (span) =>
        span.sourceKey === text.key &&
        span.sourceFrom === 1 &&
        span.sourceTo === 4
    );

    expect(whitespaceSpan).toBeDefined();
    expect(whitespaceSpan!.exact).toBe(false);
    expect(
      findSourceTextLocation(projection.sourceMap, whitespaceSpan!.pmFrom)
        ?.sourceOffset
    ).toBeUndefined();
  });

  it('maps text and element ranges without traversing the complete PM document', () => {
    const projection = projectLunarHtml(
      '<p id="a">First</p><p id="b">Second</p>'
    );
    const first = findSourceText(projection.sourceDocument, 'First');
    const second = findSourceText(projection.sourceDocument, 'Second');
    const firstSpan = projection.sourceMap.textSpans.find(
      (span) => span.sourceKey === first.key
    )!;
    const secondSpan = projection.sourceMap.textSpans.find(
      (span) => span.sourceKey === second.key
    )!;
    const state = EditorState.create({
      doc: projection.doc,
      schema: lunarSchema,
    });
    const transaction = state.tr.insertText('X', firstSpan.pmFrom + 2);
    const nodePrototype = Object.getPrototypeOf(transaction.doc);
    const descendants = jest.spyOn(nodePrototype, 'descendants');
    let mapped;
    try {
      mapped = mapLunarSourceMap(projection.sourceMap, transaction.mapping);
      expect(descendants).not.toHaveBeenCalled();
    } finally {
      descendants.mockRestore();
    }
    const mappedFirst = mapped.textSpans.find(
      (span) => span.sourceKey === first.key
    )!;
    const mappedSecond = mapped.textSpans.find(
      (span) => span.sourceKey === second.key
    )!;
    const initialFirstElement = projection.sourceMap.elements.find(
      (element) =>
        element.sourceKey ===
        findSourceElement(projection.sourceDocument, 'a').key
    )!;
    const initialSecondElement = projection.sourceMap.elements.find(
      (element) =>
        element.sourceKey ===
        findSourceElement(projection.sourceDocument, 'b').key
    )!;
    const mappedFirstElement = mapped.elements.find(
      (element) => element.sourceKey === initialFirstElement.sourceKey
    )!;
    const mappedSecondElement = mapped.elements.find(
      (element) => element.sourceKey === initialSecondElement.sourceKey
    )!;

    expect(mappedFirst.exact).toBe(false);
    expect(mappedSecond.exact).toBe(true);
    expect(mappedSecond.pmFrom).toBe(secondSpan.pmFrom + 1);
    expect(mappedSecond.pmTo).toBe(secondSpan.pmTo + 1);
    expect(mappedFirstElement).toMatchObject({
      pmFrom: initialFirstElement.pmFrom,
      pmTo: initialFirstElement.pmTo + 1,
    });
    expect(mappedSecondElement).toMatchObject({
      pmFrom: initialSecondElement.pmFrom + 1,
      pmTo: initialSecondElement.pmTo + 1,
    });
  });

  it('stores and advances the source map in ProseMirror plugin state', () => {
    const projection = projectLunarHtml('<p>Text</p>');
    const initialSourceState = {
      document: projection.sourceDocument,
      sourceMap: projection.sourceMap,
    };
    let state = EditorState.create({
      doc: projection.doc,
      plugins: [createLunarSourceMapPlugin(initialSourceState)],
    });
    const textSpan = projection.sourceMap.textSpans[0];
    state = state.apply(state.tr.insertText('X', textSpan.pmTo));

    const sourceState = getLunarSourceState(state)!;
    expect(sourceState.document).toBe(projection.sourceDocument);
    expect(sourceState.sourceMap.mapRevision).toBe(1);
  });
});
