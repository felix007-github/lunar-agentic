// @ts-nocheck
import {
  closeHistory,
  history,
  redo,
  undo,
  EditorState,
} from '@mache-hangar/lunar-editor-core/pm';
import { createAiEditorContext } from '../../plugins/ai/index';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getSourceMutationSteps,
  getSourceNodeMapOverlayChangeCount,
  getSourceNodeMapOverlayDepth,
} from '../../runtime/source/index';

const metrics: Record<string, number | string>[] = [];

function now() {
  return performance.now();
}

function record(
  name: string,
  startedAt: number,
  values: Record<string, number | string> = {}
) {
  const durationMs = Number((now() - startedAt).toFixed(2));
  metrics.push({ name, durationMs, ...values });
  expect(durationMs).toBeLessThan(30_000);
  return durationMs;
}

function createHtml(count: number, first = '<p id="p-0">Alpha 0</p>') {
  return [
    first,
    ...Array.from(
      { length: count - 1 },
      (_, index) => `<p id="p-${index + 1}">Alpha ${index + 1}</p>`
    ),
  ].join('');
}

function createState(html: string) {
  const projection = projectLunarHtml(html);
  return {
    projection,
    state: EditorState.create({
      doc: projection.doc,
      plugins: [
        createLunarSourceMapPlugin({
          document: projection.sourceDocument,
          sourceMap: projection.sourceMap,
        }),
        history(),
      ],
    }),
  };
}

function findTextPosition(state: EditorState, value: string, offset = 0) {
  let result = -1;
  state.doc.descendants((node, position) => {
    const index = node.isText ? node.text?.indexOf(value) ?? -1 : -1;
    if (index >= 0) {
      result = position + index + offset;
      return false;
    }
    return undefined;
  });
  expect(result).toBeGreaterThanOrEqual(0);
  return result;
}

function runHistoryCommand(state: EditorState, command: typeof undo) {
  let nextState: EditorState | undefined;
  const startedAt = now();
  expect(
    command(state, (transaction) => {
      nextState = state.apply(
        compileLunarSourceTransaction(state, transaction)
      );
    })
  ).toBe(true);
  expect(nextState).toBeDefined();
  return { state: nextState!, durationMs: now() - startedAt };
}

afterAll(() => {
  console.info(`[lunar-source-benchmark] ${JSON.stringify(metrics)}`);
});

describe('lunar source fixed-size performance contract', () => {
  it('projects 1000 paragraphs with one SourceNode record per logical node', () => {
    const startedAt = now();
    const projection = projectLunarHtml(createHtml(1_000));
    record('initialize-1000-paragraphs', startedAt, {
      sourceNodes: projection.sourceDocument.nodes.size,
      elements: projection.sourceMap.elements.length,
      textSpans: projection.sourceMap.textSpans.length,
    });

    expect(projection.doc.childCount).toBe(1_000);
    expect(projection.sourceMap.elements).toHaveLength(1_000);
    expect(projection.sourceMap.textSpans).toHaveLength(3_000);
  });

  it('builds a 1000-paragraph smart-document candidate index in one pass', () => {
    const { state } = createState(createHtml(1_000));
    const startedAt = now();
    const result = createAiEditorContext(state, {
      includeDocumentEditCandidates: true,
      maxDocumentEditCandidates: 1_000,
      maxContentCharacters: 100_000,
    });
    record('ai-context-1000-document-candidates', startedAt, {
      candidateCount: result.ok
        ? result.value.context.editCandidates?.length || 0
        : 0,
    });

    expect(result.ok).toBe(true);
    expect(result.value.context.editCandidates).toHaveLength(1_000);
    expect(result.value.context.editCandidatesTruncated).toBe(false);
  });

  it('edits one SourceUnit without copying the full node map or base SourceMap arrays', () => {
    const { projection, state: initialState } = createState(createHtml(1_000));
    const initialSourceState = getLunarSourceState(initialState)!;
    const untouchedNode = Array.from(
      initialSourceState.document.nodes.values()
    ).find((node) => node.kind === 'text' && node.value === 'Alpha 0')!;
    const position = findTextPosition(
      initialState,
      'Alpha 999',
      'Alpha 999'.length
    );
    const startedAt = now();
    const transaction = compileLunarSourceTransaction(
      initialState,
      closeHistory(initialState.tr.insertText('X', position))
    );
    const nextState = initialState.apply(transaction);
    const nextSourceState = getLunarSourceState(nextState)!;
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];
    const replacementCount = sourceStep.forward.mutations.reduce(
      (count, mutation) =>
        count +
        (mutation.type === 'replace-nodes' ? mutation.replacements.length : 1),
      0
    );
    record('source-unit-input-1000-paragraphs', startedAt, {
      nodeOverlayDepth: getSourceNodeMapOverlayDepth(
        nextSourceState.document.nodes
      ),
      nodeOverlayChanges: getSourceNodeMapOverlayChangeCount(
        nextSourceState.document.nodes
      ),
      sourceMapOverlays:
        nextSourceState.sourceMap.subtreeReplacements?.length || 0,
      mutationEntries: replacementCount,
      baseElementArrayReused:
        sourceStep.sourceMap.elements === projection.sourceMap.elements ? 1 : 0,
      baseTextSpanArrayReused:
        sourceStep.sourceMap.textSpans === projection.sourceMap.textSpans
          ? 1
          : 0,
    });

    expect(getSourceNodeMapOverlayDepth(nextSourceState.document.nodes)).toBe(
      1
    );
    expect(nextSourceState.document.nodes.get(untouchedNode.key)).toBe(
      untouchedNode
    );
    expect(
      getSourceNodeMapOverlayChangeCount(nextSourceState.document.nodes)
    ).toBeLessThan(10);
    expect(sourceStep.inverseSourceMap).toBe(projection.sourceMap);
    expect(sourceStep.sourceMap.elements).toBe(projection.sourceMap.elements);
    expect(sourceStep.sourceMap.textSpans).toBe(projection.sourceMap.textSpans);
    expect(sourceStep.sourceMap.subtreeReplacements).toHaveLength(1);
    expect(replacementCount).toBeLessThan(10);
  });

  it('shares the base SourceMap for a 300-paragraph source-only fallback', () => {
    const { projection, state } = createState(
      createHtml(300, '<p id="p-0">A<!--keep-->Beta</p>')
    );
    const position = findTextPosition(state, 'Beta', 1);
    const startedAt = now();
    const transaction = compileLunarSourceTransaction(
      state,
      state.tr.insertText('X', position)
    );
    const nextState = state.apply(transaction);
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];
    record('source-range-fallback-300-paragraphs', startedAt, {
      replacedElements:
        sourceStep.sourceMap.subtreeReplacements[0].elements.length,
      replacedTextSpans:
        sourceStep.sourceMap.subtreeReplacements[0].textSpans.length,
    });

    expect(sourceStep.sourceMap.elements).toBe(projection.sourceMap.elements);
    expect(sourceStep.sourceMap.textSpans).toBe(projection.sourceMap.textSpans);
    expect(sourceStep.sourceMap.subtreeReplacements).toHaveLength(1);
    expect(sourceStep.sourceMap.subtreeReplacements[0].elements).toHaveLength(
      1
    );
    expect(getLunarSourceSnapshot(nextState)?.html).toContain(
      'A<!--keep-->BXeta'
    );
  });

  it('keeps a 300-paragraph structural join synchronized', () => {
    const { state } = createState(createHtml(300));
    const boundary = state.doc.firstChild!.nodeSize;
    const startedAt = now();
    const transaction = compileLunarSourceTransaction(
      state,
      closeHistory(state.tr.join(boundary))
    );
    const nextState = state.apply(transaction);
    record('structural-join-300-paragraphs', startedAt, {
      sourceNodes: getLunarSourceState(nextState)!.document.nodes.size,
      nodeOverlayDepth: getSourceNodeMapOverlayDepth(
        getLunarSourceState(nextState)!.document.nodes
      ),
    });

    expect(nextState.doc.childCount).toBe(299);
    expect(getLunarSourceSnapshot(nextState)).toMatchObject({
      status: 'synchronized',
    });
  });

  it('reuses the inverse maps for undo and redo on a 1000-paragraph history', () => {
    let { state } = createState(createHtml(1_000));
    const position = findTextPosition(state, 'Alpha 0', 'Alpha 0'.length);
    state = state.apply(
      compileLunarSourceTransaction(
        state,
        closeHistory(state.tr.insertText('X', position))
      )
    );

    const undone = runHistoryCommand(state, undo);
    state = undone.state;
    const redone = runHistoryCommand(state, redo);
    state = redone.state;
    metrics.push({
      name: 'history-undo-redo-1000-paragraphs',
      durationMs: Number((undone.durationMs + redone.durationMs).toFixed(2)),
      nodeOverlayDepth: getSourceNodeMapOverlayDepth(
        getLunarSourceState(state)!.document.nodes
      ),
    });

    expect(getLunarSourceSnapshot(state)?.html).toContain('Alpha 0X');
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
    });
    expect(
      getSourceNodeMapOverlayDepth(getLunarSourceState(state)!.document.nodes)
    ).toBeLessThan(64);
  });
});
