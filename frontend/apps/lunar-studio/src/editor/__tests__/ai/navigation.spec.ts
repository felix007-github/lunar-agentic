/// <reference types="jest" />
import { EditorState } from '@mache-hangar/lunar-editor-core/pm';
import {
  acceptAiEditPreview,
  createAiEditPreviewPlugin,
  findAiEditNodePosition,
  showAiEditPreview,
  AI_EDIT_PROTOCOL_VERSION,
  AI_TEXT_OFFSET_UNIT,
} from '../../plugins/ai/index';
import { projectLunarHtml } from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  getLunarSourceSnapshot,
} from '../../runtime/source/index';

function accept(
  html: string,
  edits: Array<{ before: string; after?: string; bold?: boolean }>
) {
  const projection = projectLunarHtml(html, 1);
  const view = {
    state: EditorState.create({
      doc: projection.doc,
      plugins: [
        createLunarSourceMapPlugin({
          document: projection.sourceDocument,
          sourceMap: projection.sourceMap,
          sourceGeneration: 1,
        }),
        createAiEditPreviewPlugin(),
      ],
    }),
    dispatch(transaction) {
      this.state = this.state.apply(
        compileLunarSourceTransaction(this.state, transaction)
      );
    },
  };
  const operations = edits.map((edit, index) => {
    const source = [...projection.sourceDocument.nodes.values()].find(
      (node) => node.kind === 'text' && node.value === edit.before
    )!;
    const target = {
      sourceKey: source.key,
      from: 0,
      to: edit.before.length,
      expectedText: edit.before,
    };
    return edit.bold
      ? {
          operationId: `op-${index}`,
          type: 'format_selection',
          target,
          addTags: ['b'],
          removeTags: [],
        }
      : {
          operationId: `op-${index}`,
          type: 'replace_text',
          target,
          value: edit.after,
        };
  });
  const preview = showAiEditPreview(
    view as never,
    {
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: 'request',
      proposalId: 'proposal',
      baseVersion: { generation: 1, revision: 1 },
      summary: 'Update',
      operations,
    },
    { requestId: 'request' }
  );
  expect(preview.kind).toBe('previewed');
  const result = acceptAiEditPreview(view as never);
  if (result.kind !== 'accepted') throw new Error(JSON.stringify(result));
  return {
    references: result.nodeReferences,
    doc: view.state.doc,
    html: getLunarSourceSnapshot(view.state)!.html,
  };
}

describe('accepted edit navigation', () => {
  it('captures the formatted paragraph and locates it after reparse without changing the HTML', () => {
    const result = accept('<p>Before</p><p>Beta</p><p>After</p>', [
      { before: 'Beta', bold: true },
    ]);
    expect(result.references.map((item) => item.label)).toEqual(['Beta']);
    expect(result.html).toBe('<p>Before</p><p><b>Beta</b></p><p>After</p>');
    const restored = projectLunarHtml(result.html).doc;
    const pos = findAiEditNodePosition(restored, result.references[0]);
    expect(restored.nodeAt(pos!)?.textContent).toBe('Beta');
    expect(JSON.parse(JSON.stringify(result.references))).toEqual(
      result.references
    );
  });

  it('maps multiple replacements to their post-edit nodes despite length changes', () => {
    const result = accept(
      '<p>A</p><p>Unchanged</p><ul><li><p>B</p></li></ul>',
      [
        { before: 'A', after: 'Much longer first paragraph' },
        { before: 'B', after: 'Second' },
      ]
    );
    expect(result.references.map((item) => item.label)).toEqual([
      'Much longer first paragraph',
      'Second',
    ]);
    const shifted = projectLunarHtml('<p>Inserted</p>' + result.html).doc;
    result.references.forEach((reference) => {
      expect(
        shifted.nodeAt(findAiEditNodePosition(shifted, reference)!)?.textContent
      ).toBe(reference.label);
    });
  });

  it('does not follow a stale path into a changed or deleted paragraph', () => {
    const { references } = accept('<p>Beta</p><p>Other</p>', [
      { before: 'Beta', after: 'Gamma' },
    ]);
    expect(
      findAiEditNodePosition(
        projectLunarHtml('<p>Changed</p><p>Other</p>').doc,
        references[0]
      )
    ).toBeUndefined();
    expect(
      findAiEditNodePosition(
        projectLunarHtml('<p>Other</p>').doc,
        references[0]
      )
    ).toBeUndefined();
  });

  it('disambiguates repeated text using neighboring nodes after insertions', () => {
    const result = accept(
      '<p>One</p><p>Beta</p><p>Middle</p><p>Gamma</p><p>End</p>',
      [{ before: 'Beta', after: 'Gamma' }]
    );
    const shifted = projectLunarHtml('<p>Inserted</p>' + result.html).doc;
    const pos = findAiEditNodePosition(shifted, result.references[0])!;
    expect(pos).toBe(shifted.child(0).nodeSize + shifted.child(1).nodeSize);
    const ambiguous = projectLunarHtml(
      '<p>New</p><p>Gamma</p><p>New</p><p>Gamma</p><p>New</p>'
    ).doc;
    expect(
      findAiEditNodePosition(ambiguous, result.references[0])
    ).toBeUndefined();
    const deletedOriginal = projectLunarHtml(
      '<p>One</p><p>Middle</p><p>Gamma</p><p>End</p>'
    ).doc;
    expect(
      findAiEditNodePosition(deletedOriginal, result.references[0])
    ).toBeUndefined();
  });

  it('returns one link for multiple edits in a single node and links empty surviving paragraphs', () => {
    const empty = accept('<p>Beta</p>', [{ before: 'Beta', after: '' }]);
    expect(empty.references).toHaveLength(1);
    expect(findAiEditNodePosition(empty.doc, empty.references[0])).toBe(0);
    const combined = accept('<p>A <i>B</i></p>', [
      { before: 'A ', after: 'First ' },
      { before: 'B', after: 'Second' },
    ]);
    expect(combined.references.map((item) => item.label)).toEqual([
      'First Second',
    ]);
  });
});
