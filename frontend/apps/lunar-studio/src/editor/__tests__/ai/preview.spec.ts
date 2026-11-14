// @ts-nocheck
import {
  history,
  undo,
  EditorState,
  TextSelection,
} from '@mache-hangar/lunar-editor-core/pm';
import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_TEXT_OFFSET_UNIT,
  acceptAiEditPreview,
  createAiEditPreview,
  createAiEditPreviewPlugin,
  discardAiEditPreview,
  findAiEditPreviewChangeElement,
  getAiEditPreviewState,
  showAiEditPreview,
} from '../../plugins/ai/index';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  getLunarSourceSnapshot,
  getLunarSourceState,
} from '../../runtime/source/index';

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
        }),
        history(),
        createAiEditPreviewPlugin(),
      ],
    }),
  };
}

function createTestView(initialState: EditorState) {
  return {
    state: initialState,
    dispatch(transaction) {
      const prepared = compileLunarSourceTransaction(this.state, transaction);
      this.state = this.state.apply(prepared);
    },
  };
}

function findSourceText(document, value: string) {
  const node = Array.from(document.nodes.values()).find(
    (candidate) => candidate.kind === 'text' && candidate.value === value
  );
  expect(node).toBeDefined();
  return node!;
}

function findSourceElement(document, tagName: string) {
  const node = Array.from(document.nodes.values()).find(
    (candidate) => candidate.kind === 'element' && candidate.tagName === tagName
  );
  expect(node).toBeDefined();
  return node!;
}

function findTextEnd(state: EditorState, value: string) {
  let position = -1;
  state.doc.descendants((node, offset) => {
    if (node.isText && node.text === value) {
      position = offset + value.length;
      return false;
    }
  });
  expect(position).toBeGreaterThanOrEqual(0);
  return position;
}

function createProposal(sourceKey: string, operations) {
  return {
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId: 'request-1',
    proposalId: 'proposal-1',
    baseVersion: { generation: 7, revision: 12 },
    summary: 'AI text changes.',
    operations: operations.map((operation, index) => ({
      operationId: `operation-${index + 1}`,
      type: 'replace_text',
      target: { sourceKey, ...operation.target },
      value: operation.value,
    })),
  };
}

describe('Lunar AI edit preview', () => {
  it('creates JSON-safe diff data without changing editor state', () => {
    const { projection, state } = createState('<p>cat</p>');
    const text = findSourceText(projection.sourceDocument, 'cat');
    const proposal = createProposal(text.key, [
      {
        target: { from: 0, to: 3, expectedText: 'cat' },
        value: 'cart',
      },
    ]);

    const result = createAiEditPreview(state, proposal, {
      requestId: 'request-1',
    });

    expect(result.kind).toBe('previewed');
    expect(result.preview.changes[0]).toMatchObject({
      before: 'cat',
      after: 'cart',
      diff: [
        { type: 'equal', text: 'ca' },
        { type: 'insert', text: 'r' },
        { type: 'equal', text: 't' },
      ],
    });
    expect(state.doc.textContent).toBe('cat');
    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>cat</p>');
  });

  it('shows deletion and insertion decorations and discards them without editing', () => {
    const { projection, state } = createState('<p>Beta</p>');
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, [
      {
        target: { from: 0, to: 4, expectedText: 'Beta' },
        value: 'Gamma',
      },
    ]);
    const view = createTestView(state);

    expect(
      showAiEditPreview(view, proposal, { requestId: 'request-1' }).kind
    ).toBe('previewed');
    expect(getAiEditPreviewState(view.state)).toMatchObject({ stale: false });
    expect(getAiEditPreviewState(view.state)?.decorations.find()).toHaveLength(
      2
    );
    expect(view.state.doc.textContent).toBe('Beta');

    expect(discardAiEditPreview(view)).toEqual({
      kind: 'discarded',
      proposalId: 'proposal-1',
    });
    expect(getAiEditPreviewState(view.state)?.preview).toBeUndefined();
    expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>Beta</p>');
  });

  it('finds the requested preview operation without changing the document', () => {
    const { projection, state } = createState('<p>Beta</p>');
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, [
      {
        target: { from: 0, to: 4, expectedText: 'Beta' },
        value: 'Gamma',
      },
    ]);
    const view = createTestView(state);
    const editorDom = document.createElement('div');
    const target = document.createElement('span');
    target.dataset.aiOperationId = 'operation-1';
    editorDom.appendChild(target);
    view.dom = editorDom;
    showAiEditPreview(view, proposal, { requestId: 'request-1' });

    expect(findAiEditPreviewChangeElement(view, 'operation-1')).toBe(target);
    expect(view.state.doc.textContent).toBe('Beta');
    expect(
      findAiEditPreviewChangeElement(view, 'missing-operation')
    ).toBeUndefined();
  });

  it('renders a caret insertion as one insertion widget', () => {
    const { projection, state } = createState('<p>AB</p>');
    const text = findSourceText(projection.sourceDocument, 'AB');
    const proposal = createProposal(text.key, [
      {
        target: { from: 1, to: 1, expectedText: '' },
        value: 'X',
      },
    ]);
    const view = createTestView(state);

    showAiEditPreview(view, proposal, { requestId: 'request-1' });

    const previewState = getAiEditPreviewState(view.state)!;
    expect(previewState.preview?.changes[0].diff).toEqual([
      { type: 'insert', text: 'X' },
    ]);
    expect(previewState.decorations.find()).toHaveLength(1);
    expect(view.state.doc.textContent).toBe('AB');
  });

  it.each(['b', 'i'])(
    'previews and accepts a structural <%s> wrapper without duplicating text',
    (tagName) => {
      const html = '<p>Before report after</p>';
      const { projection, state } = createState(html);
      const text = findSourceText(
        projection.sourceDocument,
        'Before report after'
      );
      const proposal = {
        protocolVersion: AI_EDIT_PROTOCOL_VERSION,
        offsetUnit: AI_TEXT_OFFSET_UNIT,
        requestId: 'request-1',
        proposalId: 'proposal-1',
        baseVersion: { generation: 7, revision: 12 },
        summary: `Apply ${tagName} formatting.`,
        operations: [
          {
            operationId: 'operation-1',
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
      };
      const view = createTestView(state);

      const result = showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      });

      expect(result.kind).toBe('previewed');
      expect(result.preview.changes[0].diff).toEqual([
        { type: 'equal', text: 'report' },
      ]);
      const decorations =
        getAiEditPreviewState(view.state)?.decorations.find() || [];
      expect(decorations).toHaveLength(1);
      expect(decorations[0].type.attrs.class).toContain(
        `lunar-ai-preview__format--add-${tagName}`
      );
      expect(view.state.doc.textContent).toBe('Before report after');
      expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);

      expect(acceptAiEditPreview(view).kind).toBe('accepted');
      expect(view.state.doc.textContent).toBe('Before report after');
      expect(getLunarSourceSnapshot(view.state)?.html).toBe(
        `<p>Before <${tagName}>report</${tagName}> after</p>`
      );
    }
  );

  it('keeps a following user edit separate from the accepted format history event', () => {
    const html = '<p>Beta</p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-1',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Bold the selection.',
      operations: [
        {
          operationId: 'operation-1',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 4,
            expectedText: 'Beta',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    };
    const view = createTestView(state);
    showAiEditPreview(view, proposal, { requestId: 'request-1' });
    expect(acceptAiEditPreview(view).kind).toBe('accepted');

    view.dispatch(
      view.state.tr.insertText('!', findTextEnd(view.state, 'Beta'))
    );
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(
      '<p><b>Beta!</b></p>'
    );

    expect(undo(view.state, (transaction) => view.dispatch(transaction))).toBe(
      true
    );
    expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p><b>Beta</b></p>');
    expect(undo(view.state, (transaction) => view.dispatch(transaction))).toBe(
      true
    );
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);
  });

  it('previews multiple additive formats on the same selected text', () => {
    const { projection, state } = createState('<p>report</p>');
    const text = findSourceText(projection.sourceDocument, 'report');
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-add-underline-strike',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Add underline and strikethrough.',
      operations: [
        {
          operationId: 'operation-add-underline-strike',
          type: 'format_selection',
          target: {
            sourceKey: text.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: ['u', 's'],
          removeTags: [],
        },
      ],
    };
    const view = createTestView(state);

    expect(
      showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      }).kind
    ).toBe('previewed');
    const decoration = getAiEditPreviewState(view.state)?.decorations.find()[0];
    expect(decoration.type.attrs.class).toContain(
      'lunar-ai-preview__format--add-u'
    );
    expect(decoration.type.attrs.class).toContain(
      'lunar-ai-preview__format--add-s'
    );
    expect(decoration.type.attrs.title).toBe('Add formatting: u, s');
  });

  it('previews and accepts a multi-location formatting batch atomically', () => {
    const html = '<p>Alpha</p><p>Beta</p>';
    const { projection, state } = createState(html);
    const alpha = findSourceText(projection.sourceDocument, 'Alpha');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-format-batch',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Bold both targets.',
      operations: [
        {
          operationId: 'format-alpha',
          type: 'format_selection',
          target: {
            sourceKey: alpha.key,
            from: 0,
            to: 5,
            expectedText: 'Alpha',
          },
          addTags: ['b'],
          removeTags: [],
        },
        {
          operationId: 'format-beta',
          type: 'format_selection',
          target: {
            sourceKey: beta.key,
            from: 0,
            to: 4,
            expectedText: 'Beta',
          },
          addTags: ['b'],
          removeTags: [],
        },
      ],
    };
    const view = createTestView(state);

    expect(
      showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      }).kind
    ).toBe('previewed');
    expect(getAiEditPreviewState(view.state)?.decorations.find()).toHaveLength(
      2
    );
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);

    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(
      '<p><b>Alpha</b></p><p><b>Beta</b></p>'
    );
  });

  it('previews mixed add/remove formatting and keeps the selection for a follow-up', () => {
    const html = '<p><i>report</i></p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'report');
    const view = createTestView(state);
    view.dispatch(
      view.state.tr.setSelection(TextSelection.create(view.state.doc, 2, 8))
    );
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-mixed-format',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Replace italic with underline.',
      operations: [
        {
          operationId: 'operation-mixed-format',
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
    };

    expect(
      showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      }).kind
    ).toBe('previewed');
    const decoration = getAiEditPreviewState(view.state)?.decorations.find()[0];
    expect(decoration.type.attrs.class).toContain(
      'lunar-ai-preview__format--add-u'
    );
    expect(decoration.type.attrs.class).toContain(
      'lunar-ai-preview__format--remove-i'
    );
    expect(decoration.type.attrs['data-ai-format-add']).toBe('u');
    expect(decoration.type.attrs['data-ai-format-remove']).toBe('i');
    expect(decoration.type.attrs.title).toBe(
      'Add formatting: u; Remove formatting: i'
    );

    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    expect(
      view.state.doc.textBetween(
        view.state.selection.from,
        view.state.selection.to,
        '',
        ''
      )
    ).toBe('report');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(
      '<p><u>report</u></p>'
    );

    const nextSourceState = getLunarSourceState(view.state);
    const nextText = findSourceText(nextSourceState.document, 'report');
    const followUp = {
      ...proposal,
      requestId: 'request-2',
      proposalId: 'proposal-remove-underline',
      baseVersion: {
        generation: nextSourceState.sourceGeneration,
        revision: nextSourceState.document.revision,
      },
      summary: 'Remove underline without reselecting.',
      operations: [
        {
          operationId: 'operation-remove-underline',
          type: 'format_selection',
          target: {
            sourceKey: nextText.key,
            from: 0,
            to: 6,
            expectedText: 'report',
          },
          addTags: [],
          removeTags: ['u'],
        },
      ],
    };
    expect(
      showAiEditPreview(view, followUp, {
        requestId: 'request-2',
      }).kind
    ).toBe('previewed');
    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>report</p>');
    expect(
      view.state.doc.textBetween(
        view.state.selection.from,
        view.state.selection.to,
        '',
        ''
      )
    ).toBe('report');
  });

  it('renders a math proposal as a node deletion and a MathLive widget', () => {
    const html =
      '<p>Before <span id="formula" data-type="math" ' +
      'data-display="inline" data-latex="x^2"></span> after</p>';
    const { projection, state } = createState(html);
    const formula = findSourceElement(projection.sourceDocument, 'span');
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-1',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Correct the formula.',
      operations: [
        {
          operationId: 'operation-1',
          type: 'set_math_latex',
          target: {
            sourceKey: formula.key,
            expectedTagName: 'span',
            expectedDisplay: 'inline',
            expectedLatex: 'x^2',
          },
          value: '\\frac{x^2+1}{x-1}',
        },
      ],
    };
    const view = createTestView(state);

    showAiEditPreview(view, proposal, { requestId: 'request-1' });

    const decorations =
      getAiEditPreviewState(view.state)?.decorations.find() || [];
    const nodeDecoration = decorations.find(
      (decoration) => decoration.from < decoration.to
    );
    const widgetDecoration = decorations.find(
      (decoration) => decoration.from === decoration.to
    );
    const widget = widgetDecoration?.type.toDOM();
    expect(nodeDecoration?.type.attrs.class).toContain(
      'lunar-ai-preview__math-deletion'
    );
    expect(widget.classList.contains('lunar-ai-preview__math-insertion')).toBe(
      true
    );
    expect(widget.querySelector('math-field')?.textContent).toBe(
      '\\frac{x^2+1}{x-1}'
    );
    expect(view.state.doc.textContent).toBe('Before  after');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);
  });

  it('previews and accepts a structured formula insertion without deleting the anchor', () => {
    const html = '<p>Alpha Beta</p>';
    const { projection, state } = createState(html);
    const text = findSourceText(projection.sourceDocument, 'Alpha Beta');
    const latex = '\\frac{x^2+1}{x-1}';
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-1',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Insert a formula before the selection.',
      operations: [
        {
          operationId: 'operation-1',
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
    };
    const view = createTestView(state);

    expect(
      showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      }).kind
    ).toBe('previewed');

    const decorations =
      getAiEditPreviewState(view.state)?.decorations.find() || [];
    expect(decorations).toHaveLength(1);
    expect(decorations[0].from).toBe(decorations[0].to);
    const widget = decorations[0].type.toDOM();
    expect(widget.classList.contains('lunar-ai-preview__math-insertion')).toBe(
      true
    );
    expect(widget.querySelector('math-field')?.textContent).toBe(latex);
    expect(view.state.doc.textContent).toBe('Alpha Beta');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);

    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    const paragraph = view.state.doc.firstChild!;
    expect(paragraph.child(1).type.name).toBe('math_inline');
    expect(paragraph.child(1).attrs.latex).toBe(latex);
    expect(getLunarSourceSnapshot(view.state)?.html).toContain(
      'data-display="inline"'
    );
  });

  it('renders the summary preview with the same structure as the accepted HTML', () => {
    const html = '<h1>Contract</h1><p>Body text</p>';
    const { state } = createState(html);
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-summary-1',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Generate the document summary.',
      operations: [
        {
          operationId: 'operation-summary-1',
          type: 'upsert_summary',
          templateId: 'document-summary-v1',
          value: {
            title: 'Content Summary',
            overview: 'This is the overview.',
            keyPoints: ['First point.', 'Second point.'],
          },
        },
      ],
    };
    const view = createTestView(state);

    expect(
      showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      }).kind
    ).toBe('previewed');
    const decorations =
      getAiEditPreviewState(view.state)?.decorations.find() || [];
    expect(decorations).toHaveLength(1);
    const widget = decorations[0].type.toDOM() as HTMLElement;
    expect(widget.tagName).toBe('SECTION');
    expect(widget.classList.contains('document-summary')).toBe(true);
    expect(widget.querySelector('.document-summary__title')?.textContent).toBe(
      'Content Summary'
    );
    expect(
      widget.querySelector('.document-summary__key-points-title')?.textContent
    ).toBe('Key points');
    expect(widget.querySelectorAll('ul > li > p')).toHaveLength(2);
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);

    const previewMarkup = widget.cloneNode(true) as HTMLElement;
    previewMarkup.removeAttribute('contenteditable');
    previewMarkup.removeAttribute('data-html-editor-artifact');
    previewMarkup.removeAttribute('data-ai-operation-id');
    previewMarkup.removeAttribute('aria-label');
    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    const acceptedTemplate = document.createElement('template');
    acceptedTemplate.innerHTML = getLunarSourceSnapshot(view.state)?.html || '';
    expect(previewMarkup.outerHTML).toBe(
      acceptedTemplate.content.firstElementChild?.outerHTML
    );
  });

  it('recompiles and applies the proposal only when accepted', () => {
    const { projection, state } = createState('<p>Beta</p>');
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, [
      {
        target: { from: 0, to: 4, expectedText: 'Beta' },
        value: 'Gamma',
      },
    ]);
    const view = createTestView(state);
    showAiEditPreview(view, proposal, { requestId: 'request-1' });

    expect(acceptAiEditPreview(view)).toEqual({
      kind: 'accepted',
      proposalId: 'proposal-1',
      sourceOperationId: 'ai-edit:proposal-1',
      nodeReferences: [expect.objectContaining({ version: 1, label: 'Gamma' })],
    });
    expect(view.state.doc.textContent).toBe('Gamma');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>Gamma</p>');
    expect(getAiEditPreviewState(view.state)?.preview).toBeUndefined();
  });

  it('previews, rejects, and accepts a cross-inline replacement', () => {
    const { projection, state } = createState('<p>Alpha <b>Beta</b></p>');
    const paragraph = findSourceElement(projection.sourceDocument, 'p');
    const alpha = findSourceText(projection.sourceDocument, 'Alpha ');
    const beta = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-1',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Replace cross-inline text.',
      operations: [
        {
          operationId: 'operation-1',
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
    };
    const view = createTestView(state);

    expect(
      showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      }).kind
    ).toBe('previewed');
    expect(view.state.doc.textContent).toBe('Alpha Beta');
    expect(getAiEditPreviewState(view.state)?.decorations.find()).toHaveLength(
      2
    );
    expect(discardAiEditPreview(view).kind).toBe('discarded');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(
      '<p>Alpha <b>Beta</b></p>'
    );

    showAiEditPreview(view, proposal, { requestId: 'request-1' });
    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    expect(view.state.doc.textContent).toBe('AlXta');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(
      '<p>AlX<b>ta</b></p>'
    );
  });

  it('previews, discards, and accepts a sibling paragraph replacement', () => {
    const html = '<section><p>Alpha START</p><p>END Omega</p></section>';
    const { projection, state } = createState(html);
    const section = findSourceElement(projection.sourceDocument, 'section');
    const paragraphs = Array.from(
      projection.sourceDocument.nodes.values()
    ).filter((node) => node.kind === 'element' && node.tagName === 'p');
    const start = findSourceText(projection.sourceDocument, 'Alpha START');
    const end = findSourceText(projection.sourceDocument, 'END Omega');
    const proposal = {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request-1',
      proposalId: 'proposal-1',
      baseVersion: { generation: 7, revision: 12 },
      summary: 'Merge the selected paragraphs.',
      operations: [
        {
          operationId: 'operation-1',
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
    };
    const view = createTestView(state);

    expect(
      showAiEditPreview(view, proposal, {
        requestId: 'request-1',
      }).kind
    ).toBe('previewed');
    expect(view.state.doc.textContent).toBe('Alpha STARTEND Omega');
    expect(getAiEditPreviewState(view.state)?.decorations.find()).toHaveLength(
      2
    );
    expect(discardAiEditPreview(view).kind).toBe('discarded');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(html);

    showAiEditPreview(view, proposal, { requestId: 'request-1' });
    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    expect(view.state.doc.textContent).toBe('Alpha Summary Omega');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe(
      '<section><p>Alpha Summary Omega</p></section>'
    );
  });

  it('marks a preview stale and rejects accept after a synchronized user edit', () => {
    const { projection, state } = createState('<p>Beta</p>');
    const text = findSourceText(projection.sourceDocument, 'Beta');
    const proposal = createProposal(text.key, [
      {
        target: { from: 0, to: 4, expectedText: 'Beta' },
        value: 'Gamma',
      },
    ]);
    const view = createTestView(state);
    showAiEditPreview(view, proposal, { requestId: 'request-1' });

    const textEnd = findTextEnd(view.state, 'Beta');
    view.dispatch(view.state.tr.insertText('!', textEnd));

    expect(getAiEditPreviewState(view.state)).toMatchObject({ stale: true });
    expect(getAiEditPreviewState(view.state)?.decorations.find()).toHaveLength(
      0
    );
    expect(acceptAiEditPreview(view)).toEqual(
      expect.objectContaining({
        kind: 'rejected',
        code: 'stale-revision',
      })
    );
    expect(view.state.doc.textContent).toBe('Beta!');
    expect(getLunarSourceSnapshot(view.state)?.html).toBe('<p>Beta!</p>');
  });

  it('creates independent decorations for multiple operations', () => {
    const { projection, state } = createState('<p>abcdef</p>');
    const text = findSourceText(projection.sourceDocument, 'abcdef');
    const proposal = createProposal(text.key, [
      { target: { from: 1, to: 3, expectedText: 'bc' }, value: 'X' },
      { target: { from: 4, to: 6, expectedText: 'ef' }, value: 'YZ' },
    ]);
    const view = createTestView(state);

    showAiEditPreview(view, proposal, { requestId: 'request-1' });

    expect(getAiEditPreviewState(view.state)?.preview?.changes).toHaveLength(2);
    expect(getAiEditPreviewState(view.state)?.decorations.find()).toHaveLength(
      4
    );
  });
});
