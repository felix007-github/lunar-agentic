// @ts-nocheck
import { history, redo, undo, EditorState } from '@mache-hangar/lunar-editor-core/pm';
import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_EDIT_TRANSACTION_META,
  AI_TEXT_OFFSET_UNIT,
  compileAiEditProposal,
} from '../../plugins/ai/index';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getSourceMutationSteps,
} from '../../runtime/source/index';

function createState(
  html: string,
  options: { generation?: number; revision?: number; status?: string } = {}
) {
  const projection = projectLunarHtml(html, options.revision ?? 12);
  return {
    projection,
    state: EditorState.create({
      doc: projection.doc,
      plugins: [
        createLunarSourceMapPlugin({
          document: projection.sourceDocument,
          sourceMap: projection.sourceMap,
          sourceGeneration: options.generation ?? 7,
          status: options.status ?? 'synchronized',
          diagnostics: [],
        }),
        history(),
      ],
    }),
  };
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

function findSourceElement(document, tagName: string) {
  return findSourceNode(
    document,
    (node) => node.kind === 'element' && node.tagName === tagName
  );
}

function findSourceElementById(document, id: string) {
  return findSourceNode(
    document,
    (node) =>
      node.kind === 'element' &&
      node.attributes.some(
        (attribute) => attribute.name === 'id' && attribute.value === id
      )
  );
}

function createProposal(
  sourceKey: string,
  expectedText: string,
  value: string,
  overrides = {}
) {
  return {
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId: 'request-1',
    proposalId: 'proposal-1',
    baseVersion: { generation: 7, revision: 12 },
    summary: 'Replace source text.',
    operations: [
      {
        operationId: 'operation-1',
        type: 'replace_text',
        target: {
          sourceKey,
          from: 0,
          to: expectedText.length,
          expectedText,
        },
        value,
      },
    ],
    ...overrides,
  };
}

function runHistoryCommand(state: EditorState, command) {
  let transaction;
  expect(
    command(state, (nextTransaction) => {
      transaction = nextTransaction;
    })
  ).toBe(true);
  expect(transaction).toBeDefined();
  return state.apply(transaction!);
}

describe('Lunar AI edit proposal compiler', () => {
  it('atomically applies a text proposal while preserving surrounding source', () => {
    const html = "<p data-x = '1'>A&nbsp;<b data-y='2'>Beta</b></p>";
    const { projection, state } = createState(html);
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(beta.key, 'Beta', 'Gamma');

    const result = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(result.kind).toBe('compiled');
    expect(getSourceMutationSteps(result.transaction.steps)).toHaveLength(1);
    expect(result.transaction.getMeta(AI_EDIT_TRANSACTION_META)).toEqual({
      requestId: 'request-1',
      proposalId: 'proposal-1',
      sourceOperationId: 'ai-edit:proposal-1',
    });
    expect(compileLunarSourceTransaction(state, result.transaction)).toBe(
      result.transaction
    );

    const nextState = state.apply(result.transaction);
    expect(nextState.doc.textContent).toBe('A Gamma');
    expect(getLunarSourceSnapshot(nextState)).toMatchObject({
      status: 'synchronized',
      html: "<p data-x = '1'>A&nbsp;<b data-y='2'>Gamma</b></p>",
      lastOperationId: 'ai-edit:proposal-1',
    });
  });

  it('applies base-relative operations from the end without offset drift', () => {
    const { projection, state } = createState('<p>abcdef</p>');
    const text = findSourceText(projection.sourceDocument, 'abcdef');
    const proposal = createProposal(text.key, 'bc', 'X', {
      operations: [
        {
          operationId: 'replace-bc',
          type: 'replace_text',
          target: { sourceKey: text.key, from: 1, to: 3, expectedText: 'bc' },
          value: 'X',
        },
        {
          operationId: 'replace-ef',
          type: 'replace_text',
          target: { sourceKey: text.key, from: 4, to: 6, expectedText: 'ef' },
          value: 'YZ',
        },
      ],
    });

    const result = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(result.kind).toBe('compiled');
    expect(
      result.sourceMutation.mutations.map((mutation) => mutation.from)
    ).toEqual([4, 1]);
    const nextState = state.apply(result.transaction);
    expect(nextState.doc.textContent).toBe('aXdYZ');
    expect(getLunarSourceSnapshot(nextState)?.html).toBe('<p>aXdYZ</p>');
  });

  it('inserts text at an exact SourceTextNode caret offset', () => {
    const { projection, state } = createState('<p>AB</p>');
    const text = findSourceText(projection.sourceDocument, 'AB');
    const proposal = createProposal(text.key, '', 'X', {
      operations: [
        {
          operationId: 'insert-x',
          type: 'replace_text',
          target: { sourceKey: text.key, from: 1, to: 1, expectedText: '' },
          value: 'X',
        },
      ],
    });

    const result = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(result.kind).toBe('compiled');
    const nextState = state.apply(result.transaction);
    expect(nextState.doc.textContent).toBe('AXB');
    expect(getLunarSourceSnapshot(nextState)?.html).toBe('<p>AXB</p>');
  });

  it.each(['b', 'i', 'u', 's', 'mark', 'code', 'sup', 'sub'])(
    'wraps one trusted text selection in a safe <%s> element',
    (tagName) => {
      const html = '<p>Before report after</p>';
      const { projection, state } = createState(html);
      const text = findSourceText(
        projection.sourceDocument,
        'Before report after'
      );
      const proposal = createProposal(text.key, 'report', 'report', {
        summary: `Wrap the selected text in ${tagName}.`,
        operations: [
          {
            operationId: 'format-selection',
            type: 'format_selection',
            target: {
              sourceKey: text.key,
              from: 7,
              to: 13,
              expectedText: 'report',
            },
            addTags: [tagName],
            removeTags: [],
          },
        ],
      });

      const compiled = compileAiEditProposal(state, proposal, {
        requestId: 'request-1',
      });

      expect(compiled.kind).toBe('compiled');
      expect(compiled.changes).toEqual([
        expect.objectContaining({
          operationId: 'format-selection',
          before: 'report',
          after: 'report',
        }),
      ]);
      const nextState = state.apply(compiled.transaction);
      const wrapper = nextState.doc.firstChild!.child(1);
      expect(wrapper.type.name).toBe('cnode_inline');
      expect(wrapper.attrs.localName).toBe(tagName);
      expect(wrapper.textContent).toBe('report');
      expect(nextState.doc.textContent).toBe('Before report after');
      expect(getLunarSourceSnapshot(nextState)?.html).toBe(
        `<p>Before <${tagName}>report</${tagName}> after</p>`
      );
      expect(getLunarSourceSnapshot(nextState)?.html).not.toContain(
        '**report**'
      );
    }
  );

  it('compiles a deprecated wrap_selection proposal as an additive format', () => {
    const { projection, state } = createState('<p>report</p>');
    const text = findSourceText(projection.sourceDocument, 'report');
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'legacy-bold',
          type: 'wrap_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          tagName: 'b',
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    expect(
      getLunarSourceSnapshot(state.apply(compiled.transaction))?.html
    ).toBe('<p><b>report</b></p>');
  });

  it('undoes and redoes an AI b wrapper with SourceDocument in lockstep', () => {
    const html = "<p data-x = '1'>Before report after</p><p>Keep&nbsp;</p>";
    const { projection, state: initialState } = createState(html);
    const text = findSourceText(
      projection.sourceDocument,
      'Before report after'
    );
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'bold-selection',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 7,
            to: 13,
            expectedText: 'report',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    });
    const compiled = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });
    expect(compiled.kind).toBe('compiled');

    let state = initialState.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p data-x="1">Before <b>report</b> after</p><p>Keep&nbsp;</p>'
    );
    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p data-x="1">Before <b>report</b> after</p><p>Keep&nbsp;</p>'
    );
  });

  it('preserves an existing inline ancestor when adding another format', () => {
    const html = "<p>Before <i data-x='1'>report</i> after</p>";
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'report');
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'bold-inside-italic',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    expect(nextState.doc.textContent).toBe('Before report after');
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p>Before <i data-x="1"><b>report</b></i> after</p>'
    );
  });

  it('adds multiple formats in one structural edit', () => {
    const { projection, state } = createState('<p>report</p>');
    const text = findSourceText(projection.sourceDocument, 'report');
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'bold-and-italic',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: ['b', 'i'],
          removeTags: [],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    expect(
      nextState.doc.textBetween(
        nextState.selection.from,
        nextState.selection.to,
        '',
        ''
      )
    ).toBe('report');
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p><b><i>report</i></b></p>'
    );
  });

  it('formats multiple trusted ranges atomically without offset drift', () => {
    const html = '<p>Alpha report and report.</p><p>report</p>';
    const { projection, state } = createState(html);
    const first = findSourceText(
      projection.sourceDocument,
      'Alpha report and report.'
    );
    const second = findSourceText(projection.sourceDocument, 'report');
    const proposal = createProposal(first.key, 'report', 'report', {
      summary: 'Bold every report occurrence.',
      operations: [
        {
          operationId: 'bold-first-report',
          type: 'format_selection',
          target: {
            sourceKey: first.key,
            from: 6,
            to: 12,
            expectedText: 'report',
          },
          addTags: ['b'],
          removeTags: [],
        },
        {
          operationId: 'bold-second-report',
          type: 'format_selection',
          target: {
            sourceKey: first.key,
            from: 17,
            to: 23,
            expectedText: 'report',
          },
          addTags: ['b'],
          removeTags: [],
        },
        {
          operationId: 'bold-third-report',
          type: 'format_selection',
          target: {
            sourceKey: second.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    expect(compiled.changes).toHaveLength(3);
    expect(getSourceMutationSteps(compiled.transaction.steps)).toHaveLength(1);
    const nextState = state.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p>Alpha <b>report</b> and <b>report</b>.</p><p><b>report</b></p>'
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('removes formatting from multiple trusted ranges in one transaction', () => {
    const html = '<p><i>Alpha</i></p><p><i>Beta</i></p>';
    const { projection, state } = createState(html);
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(alpha.key, 'Alpha', 'Alpha', {
      summary: 'Remove italics from both targets.',
      operations: [
        {
          operationId: 'remove-alpha-italic',
          type: 'format_selection',
          target: {
            sourceKey: alpha.key,
            from: 0,
            to: 5,
            expectedText: 'Alpha',
          },
          addTags: [],
          removeTags: ['i'],
        },
        {
          operationId: 'remove-beta-italic',
          type: 'format_selection',
          target: {
            sourceKey: beta.key,
            from: 0,
            to: 4,
            expectedText: 'Beta',
          },
          addTags: [],
          removeTags: ['i'],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    expect(
      getLunarSourceSnapshot(state.apply(compiled.transaction))?.html
    ).toBe('<p>Alpha</p><p>Beta</p>');
  });

  it('rejects a formatting batch atomically when one target is a no-op', () => {
    const html = '<p><b>Done</b></p><p>Plain</p>';
    const { projection, state } = createState(html);
    const done = findSourceText(projection.sourceDocument, 'Done');
    const plain = findSourceText(projection.sourceDocument, 'Plain');
    const proposal = createProposal(done.key, 'Done', 'Done', {
      operations: [
        {
          operationId: 'already-bold',
          type: 'format_selection',
          target: {
            sourceKey: done.key,
            from: 0,
            to: 4,
            expectedText: 'Done',
          },
          addTags: ['b'],
          removeTags: [],
        },
        {
          operationId: 'bold-plain',
          type: 'format_selection',
          target: {
            sourceKey: plain.key,
            from: 0,
            to: 5,
            expectedText: 'Plain',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    });

    expect(
      compileAiEditProposal(state, proposal, {
        requestId: 'request-1',
      })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'unsupported-operation',
        operationId: 'already-bold',
      })
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('removes only the requested nested format and preserves the other one', () => {
    const html = '<p><b><i>report</i></b></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'report');
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'remove-italic',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: [],
          removeTags: ['i'],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    expect(getSourceMutationSteps(compiled.transaction.steps)).toHaveLength(1);
    let nextState = state.apply(compiled.transaction);
    expect(
      nextState.doc.textBetween(
        nextState.selection.from,
        nextState.selection.to,
        '',
        ''
      )
    ).toBe('report');
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p><b>report</b></p>'
    );
    nextState = runHistoryCommand(nextState, undo);
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(html);
    nextState = runHistoryCommand(nextState, redo);
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p><b>report</b></p>'
    );
  });

  it('preserves unrelated attributed inline siblings and their source identities', () => {
    const html =
      '<p><a id="keep">link</a><i>report</i><span data-x="keep">tail</span></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'report');
    const anchor = findSourceElement(projection.sourceDocument, 'a');
    const span = findSourceElement(projection.sourceDocument, 'span');
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'remove-italic-between-siblings',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: [],
          removeTags: ['i'],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    const nextDocument = getLunarSourceState(nextState).document;
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p><a id="keep">link</a>report<span data-x="keep">tail</span></p>'
    );
    expect(nextDocument.nodes.get(anchor.key)).toEqual(
      expect.objectContaining({
        key: anchor.key,
        kind: 'element',
        tagName: 'a',
        attributes: [expect.objectContaining({ name: 'id', value: 'keep' })],
      })
    );
    expect(nextDocument.nodes.get(span.key)).toEqual(
      expect.objectContaining({
        key: span.key,
        kind: 'element',
        tagName: 'span',
        attributes: [
          expect.objectContaining({ name: 'data-x', value: 'keep' }),
        ],
      })
    );
  });

  it('splits a formatting ancestor for a partial removal', () => {
    const html = '<p><i>before report after</i></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(
      projection.sourceDocument,
      'before report after'
    );
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'remove-middle-italic',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 7,
            to: 13,
            expectedText: 'report',
          },
          addTags: [],
          removeTags: ['i'],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    expect(
      nextState.doc.textBetween(
        nextState.selection.from,
        nextState.selection.to,
        '',
        ''
      )
    ).toBe('report');
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p><i>before</i> report <i>after</i></p>'
    );
  });

  it('keeps semantic NBSP characters in their original formatted branches', () => {
    const html = '<p><i>before&nbsp;report&nbsp;after</i></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(
      projection.sourceDocument,
      'before\u00a0report\u00a0after'
    );
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'remove-middle-italic-with-nbsp',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 7,
            to: 13,
            expectedText: 'report',
          },
          addTags: [],
          removeTags: ['i'],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p><i>before\u00a0</i>report<i>\u00a0after</i></p>'
    );
  });

  it('removes every matching ancestor and can add another format atomically', () => {
    const html = '<p><b><i><i>report</i></i></b></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'report');
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'italic-to-underline',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: ['u'],
          removeTags: ['i'],
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      '<p><b><u>report</u></b></p>'
    );
  });

  it('rejects an idempotent add instead of nesting the same tag', () => {
    const html = '<p><b>report</b></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'report');
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'already-bold',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    });

    expect(
      compileAiEditProposal(state, proposal, {
        requestId: 'request-1',
      })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'unsupported-operation',
        operationId: 'already-bold',
      })
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('rejects removal of an attributed wrapper or splitting attributed inline content', () => {
    for (const testCase of [
      {
        html: '<p><i class="keep">report</i></p>',
        textValue: 'report',
        from: 0,
        to: 6,
      },
      {
        html: '<p><i><a id="keep">before report after</a></i></p>',
        textValue: 'before report after',
        from: 7,
        to: 13,
      },
    ]) {
      const { projection, state } = createState(testCase.html);
      const text = findSourceText(
        projection.sourceDocument,
        testCase.textValue
      );
      const proposal = createProposal(text.key, 'report', 'report', {
        operations: [
          {
            operationId: 'unsafe-remove',
            type: 'format_selection',
            target: {
              sourceKey: text.key,
              from: testCase.from,
              to: testCase.to,
              expectedText: 'report',
            },
            addTags: [],
            removeTags: ['i'],
          },
        ],
      });

      expect(
        compileAiEditProposal(state, proposal, {
          requestId: 'request-1',
        })
      ).toEqual(
        expect.objectContaining({
          kind: 'rejected',
          code: 'unsupported-operation',
          operationId: 'unsafe-remove',
        })
      );
      expect(getLunarSourceSnapshot(state)?.html).toBe(testCase.html);
    }
  });

  it('rejects splitting an attrless semantic inline ancestor such as q', () => {
    const html = '<p><i><q>before report after</q></i></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(
      projection.sourceDocument,
      'before report after'
    );
    const proposal = createProposal(text.key, 'report', 'report', {
      operations: [
        {
          operationId: 'unsafe-semantic-split',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 7,
            to: 13,
            expectedText: 'report',
          },
          addTags: [],
          removeTags: ['i'],
        },
      ],
    });

    expect(
      compileAiEditProposal(state, proposal, {
        requestId: 'request-1',
      })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'unsupported-operation',
        operationId: 'unsafe-semantic-split',
      })
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('rejects superscript plus subscript but allows switching between them', () => {
    const html = '<p><sub>2</sub></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, '2');
    const target = {
      sourceKey: text.key,
      from: 0,
      to: 1,
      expectedText: '2',
    };
    const invalid = createProposal(text.key, '2', '2', {
      operations: [
        {
          operationId: 'add-sup-with-sub',
          type: 'format_selection',
          target,
          addTags: ['sup'],
          removeTags: [],
        },
      ],
    });
    expect(
      compileAiEditProposal(state, invalid, {
        requestId: 'request-1',
      })
    ).toEqual(expect.objectContaining({ kind: 'rejected' }));

    const switching = createProposal(text.key, '2', '2', {
      operations: [
        {
          operationId: 'switch-to-sup',
          type: 'format_selection',
          target,
          addTags: ['sup'],
          removeTags: ['sub'],
        },
      ],
    });
    const compiled = compileAiEditProposal(state, switching, {
      requestId: 'request-1',
    });
    expect(compiled.kind).toBe('compiled');
    expect(
      getLunarSourceSnapshot(state.apply(compiled.transaction))?.html
    ).toBe('<p><sup>2</sup></p>');
  });

  it('rejects an inline wrapper when the selected parent only accepts text', () => {
    const html = '<pre>abc</pre>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'abc');
    const proposal = createProposal(text.key, 'abc', 'abc', {
      operations: [
        {
          operationId: 'bold-code-block',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 3,
            expectedText: 'abc',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    });

    expect(
      compileAiEditProposal(state, proposal, {
        requestId: 'request-1',
      })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'unsupported-operation',
        operationId: 'bold-code-block',
      })
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('inserts a structured inline formula before one trusted text selection', () => {
    const html = '<p>Alpha Beta</p>';
    const { projection, state: initialState } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'Alpha Beta');
    const latex = '\\frac{x^2+1}{x-1}+\\sqrt{x^2+4}';
    const proposal = createProposal(text.key, 'Beta', latex, {
      operations: [
        {
          operationId: 'insert-formula',
          type: 'insert_math',
          target: {
            anchor: {
              sourceKey: text.key,
              from: 6,
              to: 10,
              expectedText: 'Beta',
            },
            placement: 'before',
            display: 'inline',
          },
          value: latex,
        },
      ],
    });

    const compiled = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    expect(compiled.changes).toEqual([
      expect.objectContaining({
        operationId: 'insert-formula',
        before: '',
        after: latex,
        pmFrom: 7,
        pmTo: 7,
      }),
    ]);
    expect(getSourceMutationSteps(compiled.transaction.steps)).toHaveLength(1);

    let state = initialState.apply(compiled.transaction);
    const paragraph = state.doc.firstChild!;
    expect(paragraph.childCount).toBe(3);
    expect(paragraph.child(0).text).toBe('Alpha ');
    expect(paragraph.child(1).type.name).toBe('math_inline');
    expect(paragraph.child(1).attrs.latex).toBe(latex);
    expect(paragraph.child(1).attrs.sourceKey).toEqual(expect.any(String));
    expect(paragraph.child(2).text).toBe('Beta');
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      `<p>Alpha <span data-type="math" data-display="inline" data-latex="${latex}"></span>Beta</p>`
    );

    state = runHistoryCommand(state, undo);
    expect(state.doc.textContent).toBe('Alpha Beta');
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('inserts and updates one fixed-format summary at the document start', () => {
    const html = '<h1>Contract</h1><p>Alpha &amp; Beta</p>';
    const { state: initialState } = createState(html);
    const proposal = createProposal('', '', '', {
      summary: 'Generate the document summary.',
      operations: [
        {
          operationId: 'upsert-summary',
          type: 'upsert_summary',
          templateId: 'document-summary-v1',
          value: {
            title: 'Content Summary',
            overview: 'This explains the Alpha < Beta relationship.',
            keyPoints: ['Preserve the & character', 'Use a fixed structure'],
          },
        },
      ],
    });

    const inserted = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });
    expect(inserted.kind).toBe('compiled');
    expect(inserted.changes[0]).toEqual(
      expect.objectContaining({
        operationId: 'upsert-summary',
        before: '',
        pmFrom: 0,
        pmTo: 0,
      })
    );
    let state = initialState.apply(inserted.transaction);
    let sourceHtml = getLunarSourceSnapshot(state)?.html || '';
    expect(sourceHtml.startsWith('<section class="document-summary"')).toBe(
      true
    );
    expect(sourceHtml).toContain('data-content-type="ai-summary"');
    expect(sourceHtml).toContain('Alpha &lt; Beta');
    expect(sourceHtml).toContain('Preserve the &amp; character');
    expect(sourceHtml).toContain('Key points');
    expect(sourceHtml.endsWith(html)).toBe(true);

    const updateProposal = {
      ...proposal,
      proposalId: 'proposal-2',
      baseVersion: {
        generation: 7,
        revision: getLunarSourceState(state)!.document.revision,
      },
      operations: [
        {
          ...proposal.operations[0],
          value: {
            title: 'Content Summary',
            overview: 'This is the updated overview.',
            keyPoints: ['A new key point'],
          },
        },
      ],
    };
    const updated = compileAiEditProposal(state, updateProposal, {
      requestId: 'request-1',
    });
    expect(updated.kind).toBe('compiled');
    state = state.apply(updated.transaction);
    sourceHtml = getLunarSourceSnapshot(state)?.html || '';
    expect(sourceHtml.match(/data-content-type="ai-summary"/g)).toHaveLength(1);
    expect(sourceHtml).toContain('This is the updated overview.');
    expect(sourceHtml).not.toContain('Alpha &lt; Beta');

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toContain('Content Summary');
  });

  it('undoes and redoes ProseMirror and SourceDocument together', () => {
    const html = '<p>Alpha Beta</p>';
    const { projection, state: initialState } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'Alpha Beta');
    const proposal = createProposal(text.key, 'Beta', 'Gamma', {
      operations: [
        {
          operationId: 'operation-1',
          type: 'replace_text',
          target: {
            sourceKey: text.key,
            from: 6,
            to: 10,
            expectedText: 'Beta',
          },
          value: 'Gamma',
        },
      ],
    });
    const compiled = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });
    expect(compiled.kind).toBe('compiled');

    let state = initialState.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>Alpha Gamma</p>');
    state = runHistoryCommand(state, undo);
    expect(state.doc.textContent).toBe('Alpha Beta');
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    state = runHistoryCommand(state, redo);
    expect(state.doc.textContent).toBe('Alpha Gamma');
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>Alpha Gamma</p>');
  });

  it('compiles one cross-inline selection through the SourceUnit pipeline', () => {
    const html = "<p data-x='1'>Alpha <b data-y='2'>Beta</b> Omega</p>";
    const { projection, state: initialState } = createState(html);
    const paragraph = findSourceElement(projection.sourceDocument, 'p');
    const alpha = findSourceText(projection.sourceDocument, 'Alpha ');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(alpha.key, 'Alpha ', 'Summary', {
      operations: [
        {
          operationId: 'replace-cross-inline',
          type: 'replace_selection',
          target: {
            sourceUnitKey: paragraph.key,
            ranges: [
              { sourceKey: alpha.key, from: 2, to: 6, expectedText: 'pha ' },
              { sourceKey: beta.key, from: 0, to: 2, expectedText: 'Be' },
            ],
            expectedText: 'pha Be',
          },
          value: 'X',
        },
      ],
    });

    const compiled = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    expect(compiled.changes).toEqual([
      expect.objectContaining({
        operationId: 'replace-cross-inline',
        sourceKey: paragraph.key,
        sourceRanges: proposal.operations[0].target.ranges,
        before: 'pha Be',
        after: 'X',
      }),
    ]);
    expect(getSourceMutationSteps(compiled.transaction.steps)).toHaveLength(1);
    expect(compiled.sourceMutation.operationId).toBe('ai-edit:proposal-1');

    let state = initialState.apply(compiled.transaction);
    expect(state.doc.textContent).toBe('AlXta Omega');
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p data-x="1">AlX<b data-y="2">ta</b> Omega</p>'
    );
    state = runHistoryCommand(state, undo);
    expect(state.doc.textContent).toBe('Alpha Beta Omega');
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    state = runHistoryCommand(state, redo);
    expect(state.doc.textContent).toBe('AlXta Omega');
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p data-x="1">AlX<b data-y="2">ta</b> Omega</p>'
    );
  });

  it('compiles visible text when formatted source whitespace is normalized', () => {
    const html = '<p>Alpha \n  <b>Beta</b></p>';
    const { projection, state } = createState(html);
    const paragraph = findSourceElement(projection.sourceDocument, 'p');
    const alpha = findSourceNode(
      projection.sourceDocument,
      (node) => node.kind === 'text' && node.value.startsWith('Alpha')
    );
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(alpha.key, alpha.value, 'X', {
      operations: [
        {
          operationId: 'replace-normalized-selection',
          type: 'replace_selection',
          target: {
            sourceUnitKey: paragraph.key,
            ranges: [
              {
                sourceKey: alpha.key,
                from: 2,
                to: alpha.value.length,
                expectedText: alpha.value.slice(2),
              },
              { sourceKey: beta.key, from: 0, to: 2, expectedText: 'Be' },
            ],
            expectedText: 'pha Be',
          },
          value: 'X',
        },
      ],
    });

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    expect(nextState.doc.textContent).toBe('AlXta');
    expect(getLunarSourceSnapshot(nextState)?.html).toBe('<p>AlX<b>ta</b></p>');
  });

  it('compiles a sibling paragraph range through the structural source pipeline', () => {
    const html = [
      "<section id='scope'>",
      "<p id='first'>Alpha START</p>",
      "<p id='second'>END Omega</p>",
      "<p id='keep'>Keep</p>",
      '</section>',
    ].join('');
    const { projection, state: initialState } = createState(html);
    const section = findSourceElementById(projection.sourceDocument, 'scope');
    const first = findSourceElementById(projection.sourceDocument, 'first');
    const second = findSourceElementById(projection.sourceDocument, 'second');
    const start = findSourceText(projection.sourceDocument, 'Alpha START');
    const end = findSourceText(projection.sourceDocument, 'END Omega');
    const proposal = createProposal(start.key, 'START', 'Summary', {
      operations: [
        {
          operationId: 'replace-block-range',
          type: 'replace_block_range',
          target: {
            parentSourceKey: section.key,
            sourceUnitKeys: [first.key, second.key],
            start: {
              sourceKey: start.key,
              from: 6,
              to: 11,
              expectedText: 'START',
            },
            end: {
              sourceKey: end.key,
              from: 0,
              to: 3,
              expectedText: 'END',
            },
            expectedText: 'START\nEND',
          },
          value: 'Summary',
        },
      ],
    });

    const compiled = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    expect(compiled.changes).toEqual([
      expect.objectContaining({
        sourceKey: section.key,
        before: 'START\nEND',
        after: 'Summary',
        sourceRanges: [
          proposal.operations[0].target.start,
          proposal.operations[0].target.end,
        ],
      }),
    ]);
    expect(getSourceMutationSteps(compiled.transaction.steps)).toHaveLength(1);

    let state = initialState.apply(compiled.transaction);
    expect(state.doc.textContent).toBe('Alpha Summary OmegaKeep');
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<section id='scope'><p id='first'>Alpha Summary Omega</p><p id='keep'>Keep</p></section>"
    );
    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<section id='scope'><p id='first'>Alpha Summary Omega</p><p id='keep'>Keep</p></section>"
    );
  });

  it('compiles a sibling list-item range with generated container paragraphs', () => {
    const html = [
      "<ul id='definitions'>",
      "<li id='first'>“advertisement” has the first meaning;</li>",
      "<li id='second'>“breach of development controls” has the second meaning;</li>",
      "<li id='keep'>Keep</li>",
      '</ul>',
    ].join('');
    const { projection, state } = createState(html);
    const list = findSourceElementById(
      projection.sourceDocument,
      'definitions'
    );
    const firstItem = findSourceElementById(projection.sourceDocument, 'first');
    const secondItem = findSourceElementById(
      projection.sourceDocument,
      'second'
    );
    const first = findSourceText(
      projection.sourceDocument,
      '“advertisement” has the first meaning;'
    );
    const second = findSourceText(
      projection.sourceDocument,
      '“breach of development controls” has the second meaning;'
    );
    const startOffset = first.value.indexOf('has');
    const endOffset = second.value.indexOf('”') + 1;
    const proposal = createProposal(
      first.key,
      first.value.slice(startOffset),
      '',
      {
        operations: [
          {
            operationId: 'delete-list-item-range',
            type: 'replace_block_range',
            target: {
              parentSourceKey: list.key,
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
              expectedText: `${first.value.slice(
                startOffset
              )}\n${second.value.slice(0, endOffset)}`,
            },
            value: '',
          },
        ],
      }
    );

    const compiled = compileAiEditProposal(state, proposal, {
      requestId: 'request-1',
    });

    expect(compiled.kind).toBe('compiled');
    const nextState = state.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(nextState)?.html).toBe(
      "<ul id='definitions'><li id='first'>“advertisement”  has the second meaning;</li><li id='keep'>Keep</li></ul>"
    );
  });

  it('rejects a block range with an untrusted parent or boundary text', () => {
    const { projection, state } = createState(
      '<section><p>Alpha START</p><p>END Omega</p></section>'
    );
    const section = findSourceElement(projection.sourceDocument, 'section');
    const paragraphs = Array.from(
      projection.sourceDocument.nodes.values()
    ).filter((node) => node.kind === 'element' && node.tagName === 'p');
    const start = findSourceText(projection.sourceDocument, 'Alpha START');
    const end = findSourceText(projection.sourceDocument, 'END Omega');
    const proposal = createProposal(start.key, 'START', 'Summary', {
      operations: [
        {
          operationId: 'replace-block-range',
          type: 'replace_block_range',
          target: {
            parentSourceKey: section.key,
            sourceUnitKeys: paragraphs.map((node) => node.key),
            start: {
              sourceKey: start.key,
              from: 6,
              to: 11,
              expectedText: 'START',
            },
            end: { sourceKey: end.key, from: 0, to: 3, expectedText: 'BAD' },
            expectedText: 'START\nEND',
          },
          value: 'Summary',
        },
      ],
    });

    expect(
      compileAiEditProposal(state, proposal, { requestId: 'request-1' })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'expected-text-mismatch',
      })
    );

    proposal.operations[0].target.end.expectedText = 'END';
    proposal.operations[0].target.parentSourceKey = 'invented-parent';
    expect(
      compileAiEditProposal(state, proposal, { requestId: 'request-1' })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'invalid-target-range',
      })
    );
  });

  it.each([
    [{ generation: 8, revision: 12 }, 'stale-generation'],
    [{ generation: 7, revision: 11 }, 'stale-revision'],
  ])('rejects a stale base version %o', (baseVersion, code) => {
    const { projection, state } = createState('<p>Beta</p>');
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, 'Beta', 'Gamma', { baseVersion });

    expect(
      compileAiEditProposal(state, proposal, { requestId: 'request-1' })
    ).toEqual(expect.objectContaining({ kind: 'rejected', code }));
  });

  it('rejects request and expected-text mismatches before creating a transaction', () => {
    const { projection, state } = createState('<p>Beta</p>');
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, 'Beto', 'Gamma');

    expect(
      compileAiEditProposal(state, proposal, { requestId: 'other-request' })
    ).toEqual(
      expect.objectContaining({ kind: 'rejected', code: 'request-mismatch' })
    );
    expect(
      compileAiEditProposal(state, proposal, { requestId: 'request-1' })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'expected-text-mismatch',
      })
    );
  });

  it('returns a rejection for an insertion beyond the target text', () => {
    const { projection, state } = createState('<p>Beta</p>');
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, '', 'X', {
      operations: [
        {
          operationId: 'invalid-insert',
          type: 'replace_text',
          target: { sourceKey: text.key, from: 99, to: 99, expectedText: '' },
          value: 'X',
        },
      ],
    });

    expect(
      compileAiEditProposal(state, proposal, { requestId: 'request-1' })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'invalid-target-range',
      })
    );
  });

  it('rejects an edit while source state is not synchronized', () => {
    const { projection, state } = createState('<p>Beta</p>', {
      status: 'conflict',
    });
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, 'Beta', 'Gamma');

    expect(
      compileAiEditProposal(state, proposal, { requestId: 'request-1' })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'source-state-not-synchronized',
      })
    );
    expect(getLunarSourceState(state)?.document.revision).toBe(12);
  });

  it('updates one trusted math node through the SourceUnit compiler and undo', () => {
    const original =
      '<p id="line">Before <span id="formula" data-type="math" ' +
      'data-display="inline" data-latex="x^2"></span> after</p>';
    const { projection, state: initialState } = createState(original);
    const formula = findSourceElementById(projection.sourceDocument, 'formula');
    const proposal = createProposal('', '', '', {
      summary: 'Correct the formula.',
      operations: [
        {
          operationId: 'set-formula',
          type: 'set_math_latex',
          target: {
            sourceKey: formula.key,
            expectedTagName: 'span',
            expectedDisplay: 'inline',
            expectedLatex: 'x^2',
          },
          value: 'x^3',
        },
      ],
    });

    const compiled = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });
    expect(compiled.kind).toBe('compiled');
    if (compiled.kind !== 'compiled') {
      return;
    }
    expect(compiled.changes[0]).toEqual(
      expect.objectContaining({
        before: 'x^2',
        after: 'x^3',
      })
    );
    let state = initialState.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="line">Before <span id="formula" data-type="math" ' +
        'data-display="inline" data-latex="x^3"></span> after</p>'
    );

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(original);
  });

  it('atomically deletes text and updates math in one proposal', () => {
    const original =
      '<p id="line">11111<span id="formula" data-type="math" ' +
      'data-display="inline" data-latex="x^2"></span> after</p>';
    const { projection, state: initialState } = createState(original);
    const prefix = findSourceText(projection.sourceDocument, '11111');
    const formula = findSourceElementById(projection.sourceDocument, 'formula');
    const proposal = createProposal(prefix.key, '11111', '', {
      summary: 'Correct the formula and remove its prefix.',
      operations: [
        {
          operationId: 'set-formula',
          type: 'set_math_latex',
          target: {
            sourceKey: formula.key,
            expectedTagName: 'span',
            expectedDisplay: 'inline',
            expectedLatex: 'x^2',
          },
          value: 'x^3',
        },
        {
          operationId: 'delete-prefix',
          type: 'replace_text',
          target: {
            sourceKey: prefix.key,
            from: 0,
            to: 5,
            expectedText: '11111',
          },
          value: '',
        },
      ],
    });

    const compiled = compileAiEditProposal(initialState, proposal, {
      requestId: 'request-1',
    });
    expect(compiled.kind).toBe('compiled');
    if (compiled.kind !== 'compiled') {
      return;
    }
    expect(compiled.changes).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ before: '11111', after: '' }),
        expect.objectContaining({ before: 'x^2', after: 'x^3' }),
      ])
    );
    expect(getSourceMutationSteps(compiled.transaction.steps)).toHaveLength(1);

    let state = initialState.apply(compiled.transaction);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="line"><span id="formula" data-type="math" ' +
        'data-display="inline" data-latex="x^3"></span> after</p>'
    );
    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(original);
  });

  it('does not create a partial transaction when one mixed target is stale', () => {
    const original =
      '<p>11111<span id="formula" data-type="math" ' +
      'data-display="inline" data-latex="x^2"></span></p>';
    const { projection, state } = createState(original);
    const prefix = findSourceText(projection.sourceDocument, '11111');
    const formula = findSourceElementById(projection.sourceDocument, 'formula');
    const proposal = createProposal(prefix.key, '11111', '', {
      operations: [
        {
          operationId: 'set-formula',
          type: 'set_math_latex',
          target: {
            sourceKey: formula.key,
            expectedTagName: 'span',
            expectedDisplay: 'inline',
            expectedLatex: 'stale-latex',
          },
          value: 'x^3',
        },
        {
          operationId: 'delete-prefix',
          type: 'replace_text',
          target: {
            sourceKey: prefix.key,
            from: 0,
            to: 5,
            expectedText: '11111',
          },
          value: '',
        },
      ],
    });

    expect(
      compileAiEditProposal(state, proposal, {
        requestId: 'request-1',
      })
    ).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'expected-text-mismatch',
      })
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(original);
  });
});
