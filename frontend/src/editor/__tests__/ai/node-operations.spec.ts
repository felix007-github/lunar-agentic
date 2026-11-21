// @ts-nocheck
import {
  EditorState,
  TextSelection,
  history,
  undo,
  redo,
} from '@mache-hangar/lunar-editor-core/pm';
import { projectLunarHtml } from '../../runtime/schema';
import {
  createLunarSourceMapPlugin,
  getLunarSourceSnapshot,
  getLunarSourceState,
  compileLunarSourceTransaction,
} from '../../runtime/source';
import {
  createAiEditorContext,
  compileAiEditProposal,
  createAiEditPreviewPlugin,
  showAiEditPreview,
  getAiEditPreviewState,
  acceptAiEditPreview,
} from '../../plugins/ai';
import {
  createNodeCatalog,
  parseNodeOperation,
  nodeContentHtml,
} from '../../plugins/ai/node-operations';

const html =
  '<h2>Report</h2><table><tbody><tr><td><p>Cell</p></td></tr></tbody></table><p id="keep">End</p>';
function setup(content = html) {
  const projection = projectLunarHtml(content, 12);
  let state = EditorState.create({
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
  });
  state = state.apply(
    state.tr.setSelection(TextSelection.create(state.doc, 1, 7))
  );
  const nodes = createNodeCatalog(state, 20000).nodes;
  return {
    state,
    nodes,
    view: {
      state,
      dispatch(tr) {
        this.state = this.state.apply(
          compileLunarSourceTransaction(this.state, tr)
        );
      },
    },
  };
}
function proposal(target, action, extra = {}) {
  return {
    protocolVersion: 'lunar-ai-edit/v1',
    offsetUnit: 'utf16-code-unit',
    requestId: 'r',
    proposalId: 'p',
    baseVersion: { generation: 7, revision: 12 },
    summary: action,
    operations: [
      { operationId: 'op', type: 'edit_node', action, target, ...extra },
    ],
  };
}

describe('generic document node operations', () => {
  it('offers ordered table/heading/paragraph targets and reserves context budget', () => {
    const { state, nodes } = setup();
    expect(nodes.map((n) => n.tagName)).toEqual(['h2', 'table', 'p']);
    expect(nodes[0].selected).toBe(true);
    expect(nodes.filter((n) => n.selected)).toHaveLength(1);
    const result = createAiEditorContext(state, {
      includeNodeCandidates: true,
      maxContentCharacters: 1000,
    });
    expect(result.ok).toBe(true);
    expect(result.value.context.nodeCandidates).toHaveLength(3);
    expect(
      result.value.context.budget.usedContentCharacters
    ).toBeLessThanOrEqual(1000);
  });

  it.each([
    ['delete', undefined, ['Report', 'End']],
    [
      'replace',
      [{ tagName: 'p', text: 'Replacement' }],
      ['Report', 'Replacement', 'End'],
    ],
    [
      'insert_before',
      [{ tagName: 'p', text: 'Before' }],
      ['Report', 'Before', 'Cell', 'End'],
    ],
    [
      'insert_after',
      [{ tagName: 'p', text: 'After' }],
      ['Report', 'Cell', 'After', 'End'],
    ],
  ])(
    'compiles %s through source history and preserves unrelated nodes',
    (action, content, texts) => {
      const { state, nodes, view } = setup();
      const body = proposal(
        nodes[1].target,
        action,
        content ? { content } : {}
      );
      const compiled = compileAiEditProposal(state, body, { requestId: 'r' });
      expect(compiled.kind).toBe('compiled');
      view.dispatch(compiled.transaction);
      const actual = [];
      view.state.doc.forEach((n) => actual.push(n.textContent));
      expect(actual).toEqual(texts);
      expect(getLunarSourceSnapshot(view.state).html).toContain(
        '<p id="keep">End</p>'
      );
      expect(undo(view.state, (tr) => view.dispatch(tr))).toBe(true);
      expect(getLunarSourceSnapshot(view.state).html).toBe(html);
      expect(redo(view.state, (tr) => view.dispatch(tr))).toBe(true);
      expect(getLunarSourceState(view.state).status).toBe('synchronized');
    }
  );

  it.each(['move_before', 'move_after'])(
    'moves an existing subtree with %s and supports undo',
    (action) => {
      const { state, nodes, view } = setup();
      const target = action === 'move_before' ? nodes[2] : nodes[0];
      const destination = nodes[1];
      const body = proposal(target.target, action, {
        destination: destination.target,
      });
      const compiled = compileAiEditProposal(state, body, { requestId: 'r' });
      expect(compiled.kind).toBe('compiled');
      view.dispatch(compiled.transaction);
      const actual = [];
      view.state.doc.forEach((n) => actual.push(n.textContent));
      expect(actual).toEqual(
        action === 'move_before'
          ? ['Report', 'End', 'Cell']
          : ['Cell', 'Report', 'End']
      );
      expect(undo(view.state, (tr) => view.dispatch(tr))).toBe(true);
      expect(getLunarSourceSnapshot(view.state).html).toBe(html);
    }
  );

  it('previews a whole-table deletion without changing content, then accepts it', () => {
    const { nodes, view } = setup();
    const result = showAiEditPreview(
      view,
      proposal(nodes[1].target, 'delete'),
      { requestId: 'r' }
    );
    expect(result.kind).toBe('previewed');
    expect(getLunarSourceSnapshot(view.state).html).toBe(html);
    const decoration = getAiEditPreviewState(view.state).decorations.find()[0];
    expect(view.state.doc.nodeAt(decoration.from).textContent).toBe('Cell');
    expect(acceptAiEditPreview(view).kind).toBe('accepted');
    expect(getLunarSourceSnapshot(view.state).html).not.toContain('<table>');
  });

  it('moves a child outside its container when both parents remain valid', () => {
    const original =
      '<h2>Report</h2><blockquote><p>One</p><p>Two</p></blockquote><p>End</p>';
    const { state, nodes, view } = setup(original);
    const child = nodes.find((n) => n.text === 'One');
    const container = nodes.find((n) => n.tagName === 'blockquote');
    const result = compileAiEditProposal(
      state,
      proposal(child.target, 'move_before', { destination: container.target }),
      { requestId: 'r' }
    );
    expect(result.kind).toBe('compiled');
    view.dispatch(result.transaction);
    const actual = [];
    view.state.doc.forEach((n) => actual.push(n.textContent));
    expect(actual).toEqual(['Report', 'One', 'Two', 'End']);
    expect(undo(view.state, (tr) => view.dispatch(tr))).toBe(true);
    expect(getLunarSourceSnapshot(view.state).html).toBe(original);
  });

  it('rejects stale versions, incorrect parents, self moves and mixed proposals', () => {
    const { state, nodes } = setup();
    const bodies = [
      {
        ...proposal(nodes[1].target, 'delete'),
        baseVersion: { generation: 7, revision: 11 },
      },
      proposal({ ...nodes[1].target, parentSourceKey: 'invented' }, 'delete'),
      proposal(nodes[1].target, 'move_after', { destination: nodes[1].target }),
    ];
    for (const body of bodies)
      expect(compileAiEditProposal(state, body, { requestId: 'r' }).kind).toBe(
        'rejected'
      );
    const body = proposal(nodes[1].target, 'delete');
    body.operations.push({ ...body.operations[0], operationId: 'other' });
    expect(compileAiEditProposal(state, body, { requestId: 'r' }).kind).toBe(
      'rejected'
    );
  });

  it('accepts structured list/table content and escapes model text', () => {
    expect(
      nodeContentHtml([{ tagName: 'p', text: '<script>hello</script>' }])
    ).toBe('<p>&lt;script&gt;hello&lt;/script&gt;</p>');
    expect(() =>
      nodeContentHtml([
        { tagName: 'table', children: [{ tagName: 'p', text: 'Bad' }] },
      ])
    ).toThrow();
    expect(() =>
      nodeContentHtml([
        { tagName: 'p', text: 'x', attributes: { onclick: 'bad' } },
      ])
    ).toThrow();
    expect(() =>
      nodeContentHtml([{ tagName: 'p', text: 'x'.repeat(20001) }])
    ).toThrow();
    const { state, nodes } = setup();
    const content = [
      {
        tagName: 'ul',
        children: [
          { tagName: 'li', children: [{ tagName: 'p', text: 'Item' }] },
        ],
      },
    ];
    expect(
      compileAiEditProposal(
        state,
        proposal(nodes[1].target, 'replace', { content }),
        { requestId: 'r' }
      ).kind
    ).toBe('compiled');
    expect(() =>
      parseNodeOperation({
        ...proposal(nodes[1].target, 'delete').operations[0],
        value: '<div/>',
      })
    ).toThrow();
  });
});
