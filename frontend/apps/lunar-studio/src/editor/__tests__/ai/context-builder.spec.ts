// @ts-nocheck
import { EditorState, NodeSelection, TextSelection } from '@mache-hangar/lunar-editor-core/pm';
import {
  AI_MAX_TRUNCATED_SOURCE_KEYS,
  createAiEditorContext,
  createAiRetrievalCatalog,
} from '../../plugins/ai/index';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  createLunarSourceMapPlugin,
  getLunarSourceTextSpans,
} from '../../runtime/source/index';

function createState(
  html: string,
  options: { generation?: number; revision?: number; status?: string } = {}
) {
  const revision = options.revision ?? 12;
  const projection = projectLunarHtml(html, revision);
  const state = EditorState.create({
    doc: projection.doc,
    plugins: [
      createLunarSourceMapPlugin({
        document: projection.sourceDocument,
        sourceMap: projection.sourceMap,
        sourceGeneration: options.generation ?? 7,
        status: options.status ?? 'synchronized',
        diagnostics: [],
      }),
    ],
  });
  return { projection, state };
}

function findSourceNode(document, predicate) {
  const node = Array.from(document.nodes.values()).find(predicate);
  expect(node).toBeDefined();
  return node!;
}

function findSourceText(document, value: string) {
  return findSourceNode(
    document,
    (node) => node.kind === 'text' && node.value === value
  );
}

function findSourceElement(document, id: string) {
  return findSourceNode(
    document,
    (node) =>
      node.kind === 'element' &&
      node.attributes.some(
        (attribute) => attribute.name === 'id' && attribute.value === id
      )
  );
}

function findTextSpan(sourceMap, sourceKey: string) {
  const span = getLunarSourceTextSpans(sourceMap).find(
    (candidate) => candidate.sourceKey === sourceKey && candidate.exact
  );
  expect(span).toBeDefined();
  return span!;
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

describe('Lunar AI editor context builder', () => {
  it('maps one SourceTextNode selection and builds focused structural context', () => {
    const html = [
      "<section id='law'>",
      '<h1>Interpretation</h1>',
      "<p id='first'>Alpha <b>Beta</b> Gamma</p>",
      '<p id="next">Next paragraph</p>',
      '</section>',
    ].join('');
    const { projection, state: initialState } = createState(html);
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const betaSpan = findTextSpan(projection.sourceMap, beta.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(initialState.doc, betaSpan.pmFrom, betaSpan.pmTo)
      )
    );

    const result = createAiEditorContext(state, { includeOutline: true });

    expect(result.ok).toBe(true);
    expect(result.value.baseVersion).toEqual({ generation: 7, revision: 12 });
    expect(result.value.context.selection).toEqual({
      kind: 'text',
      range: {
        sourceKey: beta.key,
        from: 0,
        to: 4,
        expectedText: 'Beta',
      },
    });
    expect(result.value.context.focusNode).toEqual(
      expect.objectContaining({
        kind: 'element',
        tagName: 'p',
        text: 'Alpha Beta Gamma',
        html: "<p id='first'>Alpha <b>Beta</b> Gamma</p>",
      })
    );
    expect(result.value.context.ancestors.map((node) => node.tagName)).toEqual([
      'section',
    ]);
    expect(
      result.value.context.nearbyNodes.map((node) => node.tagName)
    ).toEqual(['h1', 'p']);
    expect(result.value.context.outline).toEqual([
      expect.objectContaining({ level: 1, title: 'Interpretation' }),
    ]);
    expect(result.value.context.outlineTruncated).toBe(false);
    expect(result.value.context.budget).toEqual(
      expect.objectContaining({
        maxContentCharacters: 32_000,
        truncated: false,
        omittedNearbyNodeCount: 0,
      })
    );
    expect(result.value.context.budget.usedContentCharacters).toBeGreaterThan(
      0
    );
  });

  it('builds document candidates without mutating an explicit live selection', () => {
    const { projection, state: initialState } = createState(
      '<p>Law Commission report</p><p>Another Law Commission reference</p>'
    );
    const selected = findSourceText(
      projection.sourceDocument,
      'Law Commission report'
    );
    const selectedSpan = findTextSpan(projection.sourceMap, selected.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(
          initialState.doc,
          selectedSpan.pmFrom,
          selectedSpan.pmFrom + 'Law Commission'.length
        )
      )
    );

    const result = createAiEditorContext(state, {
      selectionScope: 'document',
      includeDocumentEditCandidates: true,
      maxContentCharacters: 1_000,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({ kind: 'none' });
    expect(result.value.context.editCandidates).toHaveLength(2);
    expect(state.selection.from).toBe(selectedSpan.pmFrom);
    expect(state.selection.to).toBe(
      selectedSpan.pmFrom + 'Law Commission'.length
    );
  });

  it('excludes a generated summary from later full-document context', () => {
    const { state } = createState(
      '<section data-content-type="ai-summary">' +
        '<h2>旧摘要</h2><p>不要再次总结这段文字</p>' +
        '</section><h1>正文标题</h1><p>真正的正文</p>'
    );

    const result = createAiEditorContext(state, {
      selectionScope: 'document',
      includeDocumentEditCandidates: true,
      includeOutline: true,
      maxContentCharacters: 1_000,
    });
    const catalog = createAiRetrievalCatalog(state);

    expect(result.ok).toBe(true);
    expect(
      result.value.context.editCandidates.map((candidate) => candidate.text)
    ).toEqual(['正文标题', '真正的正文']);
    expect(result.value.context.outline.map((item) => item.title)).toEqual([
      '正文标题',
    ]);
    expect(catalog.ok).toBe(true);
    expect(catalog.value.totalCandidateCount).toBe(2);
  });

  it('builds one deduplicated semantic structure with safe hierarchy metadata', () => {
    const { state } = createState(
      [
        '<section id="case">',
        '<h1>Case background</h1>',
        '<p>Intro <b>with emphasis</b> and ',
        '<span data-type="math" data-display="inline" data-latex="x^2"></span>',
        ' formula.</p>',
        '<blockquote><p>Quoted finding</p></blockquote>',
        '<ol><li>First issue</li><li>Second issue',
        '<ul><li>Nested detail</li></ul></li></ol>',
        '<table><thead><tr><th colspan="2">Result</th></tr></thead>',
        '<tbody><tr><td>Alpha</td><td>Beta</td></tr></tbody></table>',
        '</section>',
      ].join('')
    );

    const result = createAiEditorContext(state, {
      selectionScope: 'document',
      includeDocumentStructure: true,
      maxContentCharacters: 10_000,
    });

    expect(result.ok).toBe(true);
    const structure = result.value.context.documentStructure;
    expect(structure).toEqual(
      expect.objectContaining({
        version: 'semantic-blocks/v1',
        truncated: false,
      })
    );
    expect(result.value.context.editCandidates).toBeUndefined();
    expect(JSON.stringify(structure)).not.toContain('sourceKey');
    expect(JSON.stringify(structure)).not.toContain('expectedText');

    const heading = structure.blocks.find((block) => block.kind === 'heading');
    const paragraph = structure.blocks.find(
      (block) => block.kind === 'paragraph' && block.text?.startsWith('Intro')
    );
    const formula = structure.blocks.find((block) => block.kind === 'math');
    const quote = structure.blocks.find((block) => block.kind === 'quote');
    const orderedList = structure.blocks.find(
      (block) => block.kind === 'list' && block.tagName === 'ol'
    );
    const nestedItem = structure.blocks.find(
      (block) => block.kind === 'list-item' && block.text === 'Nested detail'
    );
    const headerCell = structure.blocks.find(
      (block) => block.kind === 'table-cell' && block.text === 'Result'
    );
    const betaCell = structure.blocks.find(
      (block) => block.kind === 'table-cell' && block.text === 'Beta'
    );

    expect(heading).toEqual(
      expect.objectContaining({
        tagName: 'h1',
        text: 'Case background',
        level: 1,
      })
    );
    expect(paragraph).toEqual(
      expect.objectContaining({
        sectionPath: [heading.blockId],
        text: 'Intro with emphasis and  formula.',
      })
    );
    expect(formula).toEqual(
      expect.objectContaining({
        parentId: paragraph.blockId,
        display: 'inline',
        latex: 'x^2',
      })
    );
    expect(quote).toEqual(expect.objectContaining({ kind: 'quote' }));
    expect(orderedList).toEqual(
      expect.objectContaining({
        ordered: true,
        depth: 1,
      })
    );
    expect(nestedItem).toEqual(
      expect.objectContaining({
        ordered: false,
        depth: 2,
        ordinal: 1,
      })
    );
    expect(headerCell).toEqual(
      expect.objectContaining({
        header: true,
        columnIndex: 1,
        columnSpan: 2,
      })
    );
    expect(betaCell).toEqual(
      expect.objectContaining({
        header: false,
        columnIndex: 2,
      })
    );
  });

  it('marks semantic structure as truncated instead of sending a partial summary context', () => {
    const { state } = createState('<h1>Heading</h1><p>Long paragraph</p>');

    const result = createAiEditorContext(state, {
      selectionScope: 'document',
      includeDocumentStructure: true,
      maxContentCharacters: 7,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.documentStructure).toEqual(
      expect.objectContaining({
        truncated: true,
        blocks: [expect.objectContaining({ text: 'Heading' })],
      })
    );
    expect(result.value.context.budget).toEqual(
      expect.objectContaining({
        usedContentCharacters: 7,
        truncated: true,
      })
    );
  });

  it('rebuilds one semantic summary chunk from retrieval ids with heading context', () => {
    const { state } = createState(
      [
        '<h1>First section</h1>',
        `<p>${'A'.repeat(2_200)}</p>`,
        '<h1>Second section</h1>',
        '<p>Target body</p>',
      ].join('')
    );
    const catalog = createAiRetrievalCatalog(state);
    expect(catalog.ok).toBe(true);
    const targetChunk = catalog.value.chunks.find((chunk) =>
      chunk.text.includes('Target body')
    );
    expect(targetChunk).toBeDefined();
    expect(targetChunk.text).toBe('Second section\nTarget body');

    const result = createAiEditorContext(state, {
      selectionScope: 'document',
      includeDocumentStructure: true,
      retrievedChunkIds: [targetChunk.chunkId],
      retrievalBaseVersion: catalog.value.baseVersion,
      maxContentCharacters: 10_000,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.documentStructure).toEqual(
      expect.objectContaining({
        truncated: false,
      })
    );
    expect(
      result.value.context.documentStructure.blocks
        .map((block) => block.text)
        .filter(Boolean)
    ).toEqual(['Second section', 'Target body']);
  });

  it('bounds optional source content without truncating the exact selection anchor', () => {
    const { projection, state: initialState } = createState(
      '<p id="focus">Alpha <b>Beta</b></p><p id="next">Next paragraph</p>'
    );
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const betaSpan = findTextSpan(projection.sourceMap, beta.key);
    const nextParagraph = findSourceElement(projection.sourceDocument, 'next');
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(initialState.doc, betaSpan.pmFrom, betaSpan.pmTo)
      )
    );

    const result = createAiEditorContext(state, {
      nearbySiblingCount: 1,
      maxContentCharacters: 5,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.selection.range.expectedText).toBe('Beta');
    expect(result.value.context.focusNode.text).toBe('Alpha');
    expect(result.value.context.focusNode.html).toBeUndefined();
    expect(result.value.context.nearbyNodes).toEqual([]);
    expect(result.value.context.budget).toEqual({
      maxContentCharacters: 5,
      usedContentCharacters: 5,
      truncated: true,
      omittedNearbyNodeCount: 1,
      truncatedSourceKeys: expect.arrayContaining([
        result.value.context.focusNode.sourceKey,
        nextParagraph.key,
      ]),
    });
  });

  it('represents a caret as no edit selection while preserving its focus block', () => {
    const { projection, state: initialState } = createState('<p>A😀B</p>');
    const text = findSourceText(projection.sourceDocument, 'A😀B');
    const span = findTextSpan(projection.sourceMap, text.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(initialState.doc, span.pmFrom + 3)
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({ kind: 'none' });
    expect(result.value.context.focusNode).toEqual(
      expect.objectContaining({
        tagName: 'p',
        text: 'A😀B',
      })
    );
  });

  it('uses left bias for a non-empty selection end boundary', () => {
    const { projection, state: initialState } = createState(
      '<p>Alpha<b>Beta</b></p>'
    );
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const span = findTextSpan(projection.sourceMap, alpha.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(initialState.doc, span.pmFrom, span.pmTo)
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection.range).toEqual({
      sourceKey: alpha.key,
      from: 0,
      to: 5,
      expectedText: 'Alpha',
    });
  });

  it('keeps an empty-block caret targetless while preserving the source focus', () => {
    const { projection, state: initialState } =
      createState('<p id="empty"></p>');
    const paragraph = findSourceElement(projection.sourceDocument, 'empty');
    const state = initialState.apply(
      initialState.tr.setSelection(TextSelection.create(initialState.doc, 1))
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({ kind: 'none' });
    expect(result.value.context.focusNode).toEqual(
      expect.objectContaining({
        sourceKey: paragraph.key,
        html: '<p id="empty"></p>',
      })
    );
  });

  it('builds ordered exact document edit candidates without flattening inline elements', () => {
    const { projection, state } = createState(
      '<p>Alpha</p><p>Beta <b>Gamma</b></p>'
    );
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const beta = findSourceText(projection.sourceDocument, 'Beta ');
    const gamma = findSourceText(projection.sourceDocument, 'Gamma');

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 1_000,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({ kind: 'none' });
    expect(result.value.context.editCandidates).toEqual([
      {
        candidateId: 'candidate-1',
        tagName: 'p',
        text: 'Alpha',
        target: {
          sourceKey: alpha.key,
          from: 0,
          to: 5,
          expectedText: 'Alpha',
        },
      },
      {
        candidateId: 'candidate-2',
        tagName: 'p',
        text: 'Beta ',
        blockText: 'Beta Gamma',
        target: {
          sourceKey: beta.key,
          from: 0,
          to: 5,
          expectedText: 'Beta ',
        },
      },
      {
        candidateId: 'candidate-3',
        tagName: 'p',
        text: 'Gamma',
        blockText: 'Beta Gamma',
        target: {
          sourceKey: gamma.key,
          from: 0,
          to: 5,
          expectedText: 'Gamma',
        },
      },
    ]);
    expect(result.value.context.editCandidatesTruncated).toBe(false);
  });

  it('only adds complete document candidates inside the context budget', () => {
    const { state } = createState('<p>Alpha</p><p>Beta</p>');

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 5,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.editCandidates).toEqual([
      expect.objectContaining({ candidateId: 'candidate-1', text: 'Alpha' }),
    ]);
    expect(result.value.context.editCandidatesTruncated).toBe(true);
    expect(result.value.context.budget).toEqual(
      expect.objectContaining({
        usedContentCharacters: 5,
        truncated: true,
      })
    );
  });

  it('keeps truncated source diagnostics inside the wire protocol limit', () => {
    const { state } = createState(
      Array.from(
        { length: AI_MAX_TRUNCATED_SOURCE_KEYS + 500 },
        (_, index) => `<h2>Heading ${index}</h2>`
      ).join('')
    );

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      includeOutline: true,
      maxOutlineItems: AI_MAX_TRUNCATED_SOURCE_KEYS + 500,
      maxContentCharacters: 1,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.outlineTruncated).toBe(true);
    expect(
      result.value.context.budget.truncatedSourceKeys.length
    ).toBeLessThanOrEqual(AI_MAX_TRUNCATED_SOURCE_KEYS);
  });

  it('reserves the full-document budget for exact candidates before optional block context', () => {
    const { state } = createState('<p>Alpha <b>Beta</b> Gamma</p>');

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 14,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.editCandidates).toEqual([
      expect.objectContaining({ candidateId: 'candidate-1', text: 'Alpha' }),
      expect.objectContaining({ candidateId: 'candidate-2', text: 'Beta' }),
      expect.objectContaining({ candidateId: 'candidate-3', text: 'Gamma' }),
    ]);
    expect(
      result.value.context.editCandidates?.every(
        (candidate) => candidate.blockText === undefined
      )
    ).toBe(true);
    expect(result.value.context.editCandidatesTruncated).toBe(false);
    expect(result.value.context.budget).toEqual(
      expect.objectContaining({
        usedContentCharacters: 14,
        truncated: true,
      })
    );
  });

  it('keeps more than one thousand exact candidates for inline-heavy legal HTML', () => {
    const html = `<p>${Array.from(
      { length: 1_500 },
      (_, index) => `<span>x${index}</span>`
    ).join('')}</p>`;
    const { state } = createState(html);

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 20_000,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.editCandidates).toHaveLength(1_500);
    expect(result.value.context.editCandidates?.at(-1)).toEqual(
      expect.objectContaining({ candidateId: 'candidate-1500', text: 'x1499' })
    );
    expect(result.value.context.editCandidatesTruncated).toBe(false);
  });

  it('builds a complete block retrieval catalog outside the prompt budget', () => {
    const { state } = createState(
      '<p>Alpha</p><p>Beta <b>Gamma</b></p><p>Delta</p>'
    );

    const catalogResult = createAiRetrievalCatalog(state);
    const boundedContext = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxDocumentEditCandidates: 2,
      maxContentCharacters: 1_000,
    });

    expect(catalogResult.ok).toBe(true);
    expect(catalogResult.value.totalCandidateCount).toBe(4);
    expect(catalogResult.value.totalCandidateCharacters).toBe(20);
    expect(catalogResult.value.chunks).toEqual([
      expect.objectContaining({
        chunkId: 'retrieval-chunk-1',
        tagName: 'section',
        text: 'Alpha\nBeta Gamma\nDelta',
        candidateIds: [
          'candidate-1',
          'candidate-2',
          'candidate-3',
          'candidate-4',
        ],
      }),
    ]);
    expect(boundedContext.value.context.editCandidates).toHaveLength(2);
    expect(boundedContext.value.context.editCandidatesTruncated).toBe(true);
  });

  it('rebuilds exact candidates only for retrieved aggregate windows', () => {
    const alpha = 'A'.repeat(800);
    const delta = 'D'.repeat(800);
    const { state } = createState(
      `<p>${alpha}</p><p>Beta <b>Gamma</b></p><p>${delta}</p>`
    );
    const catalogResult = createAiRetrievalCatalog(state);
    expect(catalogResult.ok).toBe(true);
    expect(catalogResult.value.chunks).toHaveLength(2);

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 2_000,
      retrievedChunkIds: ['retrieval-chunk-2'],
      retrievalBaseVersion: catalogResult.value.baseVersion,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.editCandidates).toEqual([
      expect.objectContaining({ candidateId: 'candidate-4', text: delta }),
    ]);
    expect(result.value.context.editCandidatesTruncated).toBe(true);
  });

  it('exhaustively rebuilds only candidates containing an exact literal', () => {
    const { state } = createState(
      '<p>Target phrase and context</p>' +
        '<p>Unrelated paragraph</p>' +
        '<p>Another Target phrase</p>'
    );

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 1_000,
      literalReplacement: {
        matchText: 'Target phrase',
        replacementText: '',
      },
      retrievalBaseVersion: { generation: 7, revision: 12 },
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.editCandidates).toEqual([
      expect.objectContaining({ text: 'Target phrase and context' }),
      expect.objectContaining({ text: 'Another Target phrase' }),
    ]);
    expect(result.value.context.editCandidatesTruncated).toBe(false);
    expect(result.value.context.editCandidatesCompleteForLiteral).toEqual({
      matchText: 'Target phrase',
      replacementText: '',
    });
  });

  it('exhaustively rebuilds candidates for exact literal formatting', () => {
    const { state } = createState(
      '<p>Law Commission report</p>' +
        '<p>Unrelated paragraph</p>' +
        '<p>Another Law Commission reference</p>'
    );

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 1_000,
      literalFormatting: {
        matchText: 'Law Commission',
        targetScope: 'matches',
        addTags: ['b'],
        removeTags: [],
      },
      retrievalBaseVersion: { generation: 7, revision: 12 },
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.editCandidates).toEqual([
      expect.objectContaining({ text: 'Law Commission report' }),
      expect.objectContaining({ text: 'Another Law Commission reference' }),
    ]);
    expect(result.value.context.editCandidatesTruncated).toBe(false);
    expect(
      result.value.context.editCandidatesCompleteForLiteralFormatting
    ).toEqual({
      matchText: 'Law Commission',
      targetScope: 'matches',
      addTags: ['b'],
      removeTags: [],
    });
  });

  it('exhaustively rebuilds every text run in blocks containing a literal', () => {
    const { state } = createState(
      '<p>Law <i>Commission</i> report</p>' +
        '<p>Unrelated paragraph</p>' +
        '<p>Another Law Commission reference</p>'
    );

    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 1_000,
      literalFormatting: {
        matchText: 'Law Commission',
        targetScope: 'containing-blocks',
        addTags: ['b'],
        removeTags: [],
      },
      retrievalBaseVersion: { generation: 7, revision: 12 },
    });

    expect(result.ok).toBe(true);
    expect(
      result.value.context.editCandidates.map((candidate) => candidate.text)
    ).toEqual([
      'Law',
      'Commission',
      'report',
      'Another Law Commission reference',
    ]);
    expect(
      result.value.context.editCandidatesCompleteForLiteralFormatting
    ).toEqual({
      matchText: 'Law Commission',
      targetScope: 'containing-blocks',
      addTags: ['b'],
      removeTags: [],
    });
  });

  it('coalesces many small SourceUnits into bounded retrieval windows', () => {
    const { state } = createState(
      Array.from(
        { length: 100 },
        (_, index) => `<p>Clause ${String(index).padStart(3, '0')}</p>`
      ).join('')
    );

    const catalogResult = createAiRetrievalCatalog(state);

    expect(catalogResult.ok).toBe(true);
    expect(catalogResult.value.totalCandidateCount).toBe(100);
    expect(catalogResult.value.chunks.length).toBeLessThan(5);
    expect(
      catalogResult.value.chunks.flatMap((chunk) => chunk.candidateIds)
    ).toHaveLength(100);
    expect(
      catalogResult.value.chunks.every((chunk) => chunk.text.length <= 2_000)
    ).toBe(true);
  });

  it('rejects retrieved chunks after the SourceDocument version changes', () => {
    const { state } = createState('<p>Alpha</p>');

    expect(
      createAiEditorContext(state, {
        includeDocumentEditCandidates: true,
        retrievedChunkIds: ['retrieval-chunk-1'],
        retrievalBaseVersion: { generation: 7, revision: 11 },
      })
    ).toEqual(
      expect.objectContaining({
        ok: false,
        code: 'retrieval-version-stale',
      })
    );
  });

  it('anchors a NodeSelection and focuses its nearest block ancestor', () => {
    const { projection, state: initialState } = createState(
      '<p id="picture">Before<img id="hero" src="x">After</p>'
    );
    const image = findSourceElement(projection.sourceDocument, 'hero');
    const paragraph = findSourceElement(projection.sourceDocument, 'picture');
    const projectedImage = findProjectedNode(initialState.doc, image.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        NodeSelection.create(initialState.doc, projectedImage.position)
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({
      kind: 'node',
      sourceKey: image.key,
      expectedKind: 'element',
      expectedTagName: 'img',
    });
    expect(result.value.context.focusNode.sourceKey).toBe(paragraph.key);
  });

  it('keeps a text selection and adds ordered math candidates inside it', () => {
    const { projection, state: initialState } = createState(
      '<p id="line">1111 <span id="formula" data-type="math" ' +
        'data-display="inline" data-latex="x^2"></span>11111</p>'
    );
    const left = findSourceText(projection.sourceDocument, '1111 ');
    const right = findSourceText(projection.sourceDocument, '11111');
    const formula = findSourceElement(projection.sourceDocument, 'formula');
    const leftSpan = findTextSpan(projection.sourceMap, left.key);
    const rightSpan = findTextSpan(projection.sourceMap, right.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(initialState.doc, leftSpan.pmFrom, rightSpan.pmTo)
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({
      kind: 'multi_text',
      target: {
        sourceUnitKey: findSourceElement(projection.sourceDocument, 'line').key,
        ranges: [
          {
            sourceKey: left.key,
            from: 0,
            to: 5,
            expectedText: '1111 ',
          },
          {
            sourceKey: right.key,
            from: 0,
            to: 5,
            expectedText: '11111',
          },
        ],
        expectedText: '1111 11111',
      },
    });
    expect(result.value.context.mathEditCandidates).toEqual([
      {
        candidateId: 'math-candidate-1',
        display: 'inline',
        latex: 'x^2',
        target: {
          sourceKey: formula.key,
          expectedTagName: 'span',
          expectedDisplay: 'inline',
          expectedLatex: 'x^2',
        },
      },
    ]);
    expect(result.value.context.focusNode.tagName).toBe('p');
  });

  it('adds ordered document math candidates when there is no selection', () => {
    const { projection, state } = createState(
      '<p>Before <span id="first" data-type="math" data-display="inline" ' +
        'data-latex="x^2"></span></p>' +
        '<p>After <span id="second" data-type="math" data-display="inline" ' +
        'data-latex="y^2"></span></p>'
    );
    const first = findSourceElement(projection.sourceDocument, 'first');
    const second = findSourceElement(projection.sourceDocument, 'second');

    const withoutDocumentMath = createAiEditorContext(state);
    const result = createAiEditorContext(state, {
      includeDocumentMathCandidates: true,
    });

    expect(
      withoutDocumentMath.value.context.mathEditCandidates
    ).toBeUndefined();
    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({ kind: 'none' });
    expect(result.value.context.mathEditCandidates).toEqual([
      expect.objectContaining({
        candidateId: 'math-candidate-1',
        latex: 'x^2',
        target: expect.objectContaining({ sourceKey: first.key }),
      }),
      expect.objectContaining({
        candidateId: 'math-candidate-2',
        latex: 'y^2',
        target: expect.objectContaining({ sourceKey: second.key }),
      }),
    ]);
    expect(result.value.context.mathEditCandidatesTruncated).toBe(false);
  });

  it('orders multiple math candidates inside a selected container node', () => {
    const { projection, state: initialState } = createState(
      '<p id="line">Before <span id="first" data-type="math" ' +
        'data-display="inline" data-latex="x^2"></span> between ' +
        '<span id="second" data-type="math" data-display="inline" ' +
        'data-latex="y^2"></span> after</p>'
    );
    const paragraph = findSourceElement(projection.sourceDocument, 'line');
    const first = findSourceElement(projection.sourceDocument, 'first');
    const second = findSourceElement(projection.sourceDocument, 'second');
    const projectedParagraph = findProjectedNode(
      initialState.doc,
      paragraph.key
    );
    const state = initialState.apply(
      initialState.tr.setSelection(
        NodeSelection.create(initialState.doc, projectedParagraph.position)
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({
      kind: 'node',
      sourceKey: paragraph.key,
      expectedKind: 'element',
      expectedTagName: 'p',
    });
    expect(result.value.context.mathEditCandidates).toEqual([
      expect.objectContaining({
        candidateId: 'math-candidate-1',
        latex: 'x^2',
        target: expect.objectContaining({ sourceKey: first.key }),
      }),
      expect.objectContaining({
        candidateId: 'math-candidate-2',
        latex: 'y^2',
        target: expect.objectContaining({ sourceKey: second.key }),
      }),
    ]);
  });

  it('anchors a contiguous multi-text selection inside one SourceUnit', () => {
    const { projection, state: initialState } = createState(
      '<p id="focus">Alpha <b>Beta</b></p>'
    );
    const alpha = findSourceText(projection.sourceDocument, 'Alpha ');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const paragraph = findSourceElement(projection.sourceDocument, 'focus');
    const alphaSpan = findTextSpan(projection.sourceMap, alpha.key);
    const betaSpan = findTextSpan(projection.sourceMap, beta.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(
          initialState.doc,
          alphaSpan.pmFrom + 2,
          betaSpan.pmFrom + 2
        )
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({
      kind: 'multi_text',
      target: {
        sourceUnitKey: paragraph.key,
        ranges: [
          {
            sourceKey: alpha.key,
            from: 2,
            to: 6,
            expectedText: 'pha ',
          },
          {
            sourceKey: beta.key,
            from: 0,
            to: 2,
            expectedText: 'Be',
          },
        ],
        expectedText: 'pha Be',
      },
    });
    expect(result.value.context.focusNode.sourceKey).toBe(paragraph.key);
  });

  it('anchors a continuous selection across sibling paragraph SourceUnits', () => {
    const { projection, state: initialState } = createState(
      '<p>Alpha</p><p>Beta</p>'
    );
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const alphaSpan = findTextSpan(projection.sourceMap, alpha.key);
    const betaSpan = findTextSpan(projection.sourceMap, beta.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(initialState.doc, alphaSpan.pmFrom, betaSpan.pmTo)
      )
    );

    const paragraphs = Array.from(
      projection.sourceDocument.nodes.values()
    ).filter((node) => node.kind === 'element' && node.tagName === 'p');
    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({
      kind: 'multi_block_text',
      target: {
        parentSourceKey: projection.sourceDocument.rootKey,
        sourceUnitKeys: paragraphs.map((node) => node.key),
        start: {
          sourceKey: alpha.key,
          from: 0,
          to: 5,
          expectedText: 'Alpha',
        },
        end: {
          sourceKey: beta.key,
          from: 0,
          to: 4,
          expectedText: 'Beta',
        },
        expectedText: 'Alpha\nBeta',
      },
    });
  });

  it('anchors a continuous selection across sibling list-item SourceUnits', () => {
    const { projection, state: initialState } = createState(
      [
        '<ul>',
        '<li id="first">“advertisement” has the first meaning;</li>',
        '<li id="second">“breach of development controls” has the second meaning;</li>',
        '<li id="keep">Keep</li>',
        '</ul>',
      ].join('')
    );
    const firstItem = findSourceElement(projection.sourceDocument, 'first');
    const secondItem = findSourceElement(projection.sourceDocument, 'second');
    const first = findSourceText(
      projection.sourceDocument,
      '“advertisement” has the first meaning;'
    );
    const second = findSourceText(
      projection.sourceDocument,
      '“breach of development controls” has the second meaning;'
    );
    const firstSpan = findTextSpan(projection.sourceMap, first.key);
    const secondSpan = findTextSpan(projection.sourceMap, second.key);
    const startOffset = first.value.indexOf('has');
    const endOffset = second.value.indexOf('”') + 1;
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(
          initialState.doc,
          firstSpan.pmFrom + startOffset,
          secondSpan.pmFrom + endOffset
        )
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection).toEqual({
      kind: 'multi_block_text',
      target: {
        parentSourceKey: findSourceNode(
          projection.sourceDocument,
          (node) => node.kind === 'element' && node.tagName === 'ul'
        ).key,
        sourceUnitKeys: [firstItem.key, secondItem.key],
        start: {
          sourceKey: first.key,
          from: startOffset,
          to: first.value.length,
          expectedText: first.value.slice(startOffset),
        },
        end: {
          sourceKey: second.key,
          from: 0,
          to: endOffset,
          expectedText: second.value.slice(0, endOffset),
        },
        expectedText: `${first.value.slice(startOffset)}\n${second.value.slice(
          0,
          endOffset
        )}`,
      },
    });
  });

  it('rejects a cross-paragraph selection whose SourceUnits have different parents', () => {
    const { projection, state: initialState } = createState(
      '<section><p>Alpha</p></section><section><p>Beta</p></section>'
    );
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const alphaSpan = findTextSpan(projection.sourceMap, alpha.key);
    const betaSpan = findTextSpan(projection.sourceMap, beta.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(initialState.doc, alphaSpan.pmFrom, betaSpan.pmTo)
      )
    );

    expect(createAiEditorContext(state)).toEqual(
      expect.objectContaining({
        ok: false,
        code: 'selection-spans-multiple-source-units',
      })
    );
  });

  it('keeps raw source whitespace anchors while sending visible selected text', () => {
    const { projection, state: initialState } = createState(
      '<p id="focus">Alpha \n  <b>Beta</b></p>'
    );
    const alpha = findSourceNode(
      projection.sourceDocument,
      (node) => node.kind === 'text' && node.value.startsWith('Alpha')
    );
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const alphaSpan = findTextSpan(projection.sourceMap, alpha.key);
    const betaSpan = findTextSpan(projection.sourceMap, beta.key);
    const state = initialState.apply(
      initialState.tr.setSelection(
        TextSelection.create(
          initialState.doc,
          alphaSpan.pmFrom + 2,
          betaSpan.pmFrom + 2
        )
      )
    );

    const result = createAiEditorContext(state);

    expect(result.ok).toBe(true);
    expect(result.value.context.selection.kind).toBe('multi_text');
    expect(result.value.context.selection.target.ranges[0].expectedText).toBe(
      alpha.value.slice(2)
    );
    expect(result.value.context.selection.target.expectedText).toBe('pha Be');
    expect(
      result.value.context.selection.target.ranges
        .map((range) => range.expectedText)
        .join('')
    ).not.toBe(result.value.context.selection.target.expectedText);

    const documentResult = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxContentCharacters: 1_000,
    });
    expect(documentResult.ok).toBe(true);
    expect(documentResult.value.context.editCandidates).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          text: 'Alpha',
          target: expect.objectContaining({
            sourceKey: alpha.key,
            from: 0,
            to: 5,
            expectedText: 'Alpha',
          }),
        }),
      ])
    );
  });

  it('does not create AI context from an unsynchronized source state', () => {
    const { state } = createState('<p>Text</p>', { status: 'conflict' });

    expect(createAiEditorContext(state)).toEqual(
      expect.objectContaining({
        ok: false,
        code: 'source-not-synchronized',
      })
    );
  });
});
