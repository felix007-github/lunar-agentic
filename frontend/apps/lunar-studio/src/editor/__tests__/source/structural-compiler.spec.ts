// @ts-nocheck
import {
  Fragment,
  joinBackward,
  splitBlock,
  closeHistory,
  history,
  redo,
  undo,
  EditorState,
  TextSelection,
} from '@mache-hangar/lunar-editor-core/pm';
import {
  lunarSchema,
  projectLunarHtml,
  projectLunarSourceDocument,
} from '../../runtime/schema/index';
import {
  compileSourceRangeFallback,
  createLunarSourceMapPlugin,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getLunarSourceElementRanges,
  getLunarSourceTextSpans,
} from '../../runtime/source/index';
import { compileSourceStructuralTransaction } from '@mache-hangar/lunar-editor-core/source/structural-compiler';
import { collectSourceSubtreeKeys } from '@mache-hangar/lunar-editor-core/source/scoped-projection';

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

function compileTransaction(state: EditorState, transaction) {
  const sourceState = getLunarSourceState(state)!;
  const textResult = compileSourceRangeFallback(
    transaction,
    sourceState.document,
    sourceState.sourceMap
  );
  if (textResult.kind !== 'unsupported') {
    return textResult;
  }
  return compileSourceStructuralTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap
  );
}

function applyCompiled(state: EditorState, transaction) {
  const result = compileTransaction(state, transaction);
  if (result.kind !== 'compiled') {
    throw new Error(`${result.code}: ${result.message}`);
  }
  return state.apply(result.transaction);
}

function runHistoryCommand(state: EditorState, command: typeof undo) {
  let nextState: EditorState | undefined;
  const handled = command(state, (transaction) => {
    const result = compileTransaction(state, transaction);
    expect(result.kind).toBe('skipped');
    nextState = state.apply(result.transaction);
  });
  expect(handled).toBe(true);
  expect(nextState).toBeDefined();
  return nextState!;
}

function expectElementRangesMatchProjection(state: EditorState) {
  const sourceState = getLunarSourceState(state)!;
  const projection = projectLunarSourceDocument(sourceState.document);
  expect(projection.doc.eq(state.doc)).toBe(true);
  expect(getLunarSourceElementRanges(sourceState.sourceMap)).toEqual(
    projection.sourceMap.elements
  );
}

describe('source structural transaction compiler', () => {
  it('does not accumulate detached nodes through repeated splits, joins, undo and redo', () => {
    const html = "<p id='a'>OneTwo</p><!--keep--><custom>Keep&nbsp;Me</custom>";
    let state = createState(html);
    const original = getLunarSourceState(state)!.document;
    const expectReachableNodes = () => {
      const document = getLunarSourceState(state)!.document;
      expect(new Set(document.nodes.keys())).toEqual(
        collectSourceSubtreeKeys(document, [document.rootKey])
      );
      expectElementRangesMatchProjection(state);
    };

    for (let index = 0; index < 6; index++) {
      state = applyCompiled(state, closeHistory(state.tr.split(4)));
      expectReachableNodes();
      state = applyCompiled(
        state,
        closeHistory(state.tr.join(state.doc.firstChild!.nodeSize))
      );
      expectReachableNodes();
      expect(getLunarSourceSnapshot(state)?.html).toBe(html);
      expect(getLunarSourceState(state)!.document.nodes.size).toBe(original.nodes.size);
    }

    const joinedNodes = new Map(getLunarSourceState(state)!.document.nodes);
    state = runHistoryCommand(state, undo);
    expect(state.doc.firstChild!.textContent).toBe('One');
    expectReachableNodes();
    state = runHistoryCommand(state, redo);
    expectReachableNodes();
    expect(new Map(getLunarSourceState(state)!.document.nodes)).toEqual(joinedNodes);
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
  });

  it('keeps the source synchronized when an empty paragraph at the end of a list item is removed', () => {
    const html = [
      '<ul><li>Owner<ol>',
      '<li>First</li>',
      '<li>Last <a href="/law">Link</a>, tail</li>',
      '</ol></li></ul>',
      '<p>After</p>',
    ].join('');
    let state = createState(html);
    let lastTextEnd = -1;
    state.doc.descendants((node, position) => {
      if (node.isText && node.text === ', tail') {
        lastTextEnd = position + node.nodeSize;
      }
    });
    state = state.apply(
      state.tr.setSelection(TextSelection.create(state.doc, lastTextEnd))
    );

    let enterTransaction;
    expect(
      splitBlock(state, (transaction) => {
        enterTransaction = transaction;
      })
    ).toBe(true);
    state = applyCompiled(state, enterTransaction!);

    let backspaceTransaction;
    expect(
      joinBackward(state, (transaction) => {
        backspaceTransaction = transaction;
      })
    ).toBe(true);
    state = applyCompiled(state, backspaceTransaction!);

    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html,
    });
    expectElementRangesMatchProjection(state);
  });

  it('merges sibling paragraphs while preserving untouched sibling source', () => {
    const html =
      "<!--head--><p data-x = '1'>One</p>\n<p id=\"b\">Two</p><custom a='x'>Keep&nbsp;Me</custom>";
    let state = createState(html);
    const boundary = state.doc.firstChild!.nodeSize;

    state = applyCompiled(state, closeHistory(state.tr.join(boundary)));

    expect(state.doc.textContent).toBe('OneTwoKeep\u00a0Me');
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: "<!--head--><p data-x = '1'>OneTwo</p><custom a='x'>Keep&nbsp;Me</custom>",
    });
  });

  it('splits a paragraph and assigns a new source identity without duplicating id', () => {
    const html = '<p id=\'a\' data-x = "1">OneTwo</p><custom>Keep</custom>';
    let state = createState(html);

    state = applyCompiled(state, closeHistory(state.tr.split(4)));

    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: '<p id=\'a\' data-x = "1">One</p><p data-x="1">Two</p><custom>Keep</custom>',
    });
    const paragraphKeys = [];
    state.doc.forEach((node) => {
      if (node.type.name === 'paragraph') {
        paragraphKeys.push(node.attrs.sourceKey);
      }
    });
    expect(new Set(paragraphKeys.slice(0, 2)).size).toBe(2);
    expect(paragraphKeys[2]).toBeNull();
    expectElementRangesMatchProjection(state);
  });

  it('inserts pasted block nodes between untouched siblings', () => {
    const html = '<p id="a">One</p><p id="b">Two</p>';
    let state = createState(html);
    const boundary = state.doc.firstChild!.nodeSize;
    const pasted = Fragment.fromArray([
      lunarSchema.node('paragraph', undefined, [lunarSchema.text('New A')]),
      lunarSchema.node('paragraph', undefined, [lunarSchema.text('New B')]),
    ]);

    state = applyCompiled(
      state,
      closeHistory(state.tr.insert(boundary, pasted))
    );

    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: '<p id="a">One</p><p>New A</p><p>New B</p><p id="b">Two</p>',
    });
    expectElementRangesMatchProjection(state);
  });

  it('imports pasted inline element content inside the affected paragraph', () => {
    let state = createState("<p data-x = '1'>One</p><p>Keep</p>");
    const bold = lunarSchema.node(
      'cnode_inline',
      {
        htmlAttrs: {},
        localName: 'b',
        sourceKey: null,
      },
      [lunarSchema.text('Bold')]
    );

    state = applyCompiled(state, state.tr.insert(4, bold));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<p data-x = '1'>One<b>Bold</b></p><p>Keep</p>"
    );
  });

  it('compiles a deletion spanning two paragraphs', () => {
    let state = createState('<p>Alpha</p><p>Beta</p><p>Keep</p>');
    const secondStart = state.doc.firstChild!.nodeSize + 1;

    state = applyCompiled(
      state,
      closeHistory(state.tr.delete(3, secondStart + 2))
    );

    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: '<p>Alta</p><p>Keep</p>',
    });
  });

  it('keeps the caret at the start of a multi-block deletion before a table', () => {
    const html = [
      '<p id="a">Keep before DELETE A</p>',
      '<p id="b">DELETE B</p>',
      '<p id="c">DELETE C</p>',
      '<p id="d">Keep after</p>',
      '<table><tbody><tr><td></td><td>Signature</td></tr></tbody></table>',
    ].join('');
    let state = createState(html);
    let from = -1;
    let to = -1;
    state.doc.descendants((node, position) => {
      if (node.isText && node.text?.includes('DELETE A')) {
        from = position + node.text.indexOf('DELETE A');
      }
      if (node.isText && node.text?.includes('DELETE C')) {
        to = position + node.text.indexOf('DELETE C') + 'DELETE C'.length;
      }
    });
    state = state.apply(
      state.tr.setSelection(TextSelection.create(state.doc, from, to))
    );

    state = applyCompiled(state, closeHistory(state.tr.deleteSelection()));

    expect(state.selection.from).toBe(state.selection.to);
    expect(state.selection.from).toBe(state.selection.$from.end());
    expect(state.selection.$from.parent.type.name).toBe('paragraph');
    expect(state.selection.$from.parent.textContent).toBe('Keep before ');
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="a">Keep before </p><p id="d">Keep after</p>' +
        '<table><tbody><tr><td></td><td>Signature</td></tr></tbody></table>'
    );

    state = applyCompiled(state, state.tr.insertText('Replacement'));
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="a">Keep before Replacement</p><p id="d">Keep after</p>' +
        '<table><tbody><tr><td></td><td>Signature</td></tr></tbody></table>'
    );
  });

  it('preserves a page marker before a multi-block deletion', () => {
    const pageMarker = [
      '<!-- page_number: 50 -->',
      '<div id="html-page-section-50" class="html-page-section html-page-marker" ',
      'data-page-number="50" contenteditable="false">Page 50</div>',
    ].join('');
    const html = [
      '<div id="appendix" data-type="appendix">',
      pageMarker,
      '<p id="before">Unselected page content</p>',
      '<h2 id="part">PART 2</h2>',
      '<p id="conditions">Conditions</p>',
      '<h5 id="design"><b>Design parameters</b><br></h5>',
      '<p id="first"><b>10.</b> First selected line.</p>',
      '<p id="second">(2) Second selected line.</p>',
      '<p id="after">Table 3</p>',
      '</div>',
    ].join('');
    let state = createState(html);
    let from = -1;
    let to = -1;
    state.doc.descendants((node, position) => {
      if (node.isText && node.text === 'Design parameters') {
        from = position;
      }
      if (node.isText && node.text === '(2) Second selected line.') {
        to = position + node.nodeSize;
      }
    });
    state = state.apply(
      state.tr.setSelection(TextSelection.create(state.doc, from, to))
    );

    state = applyCompiled(state, closeHistory(state.tr.deleteSelection()));

    let pageMarkerCount = 0;
    state.doc.descendants((node) => {
      if (node.type.name === 'page_marker') {
        pageMarkerCount += 1;
      }
    });
    expect(pageMarkerCount).toBe(1);
    expect(getLunarSourceSnapshot(state)?.html).toContain(
      '<!-- page_number: 50 -->'
    );
    expect(getLunarSourceSnapshot(state)?.html).toContain(
      '<p id="before">Unselected page content</p>'
    );
    expect(getLunarSourceSnapshot(state)?.html).toContain(
      '<p id="after">Table 3</p>'
    );
  });

  it('restores the caret inside retained inline text after a multi-block deletion', () => {
    const html = [
      '<div id="appendix" data-type="appendix">',
      '<h5 id="design"><b>Design parameters</b><br></h5>',
      '<p id="first"><b>10.</b> First selected line.</p>',
      '<p id="second">(2) Second selected line.</p>',
      '<p id="after">Table 3</p>',
      '</div>',
    ].join('');
    let state = createState(html);
    let from = -1;
    let to = -1;
    state.doc.descendants((node, position) => {
      if (node.isText && node.text === 'Design parameters') {
        from = position + 'Design'.length;
      }
      if (node.isText && node.text === '(2) Second selected line.') {
        to = position + node.nodeSize;
      }
    });
    state = state.apply(
      state.tr.setSelection(TextSelection.create(state.doc, from, to))
    );

    state = applyCompiled(state, closeHistory(state.tr.deleteSelection()));

    expect(state.selection.$from.parent.type.name).toBe('cnode_inline');
    expect(state.selection.$from.parent.textContent).toBe('Design');
    expect(state.selection.$from.parentOffset).toBe('Design'.length);

    const caret = state.selection.from;
    state = applyCompiled(state, state.tr.delete(caret - 1, caret));
    expect(getLunarSourceSnapshot(state)?.html).toContain('<b>Desig</b>');
    expect(getLunarSourceSnapshot(state)?.html).not.toContain('<b>Design</b>');
  });

  it('uses a nested list as the stable parent when joining list items', () => {
    const html =
      "<ol id='list'><li id='a'>One</li><li id='b'>Two</li><li id='c'>Keep</li></ol>";
    let state = createState(html);
    const listItemPositions = [];
    state.doc.descendants((node, position) => {
      if (node.type.name === 'list_item') {
        listItemPositions.push(position);
      }
    });

    state = applyCompiled(
      state,
      closeHistory(state.tr.join(listItemPositions[1]))
    );

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<ol id='list'><li id='a'>OneTwo</li><li id='c'>Keep</li></ol>"
    );
  });

  it('undoes and redoes a structural source mutation with the same history event', () => {
    const html = '<p id="a">One</p>\n<p id="b">Two</p><p>Keep</p>';
    let state = createState(html);
    const boundary = state.doc.firstChild!.nodeSize;
    state = applyCompiled(state, closeHistory(state.tr.join(boundary)));
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="a">OneTwo</p><p>Keep</p>'
    );

    state = runHistoryCommand(state, undo);
    expect(state.doc.textContent).toBe('OneTwoKeep');
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="a">OneTwo</p><p>Keep</p>'
    );
  });

  it('undoes a grouped structural deletion and follow-up text deletion in source order', () => {
    const html =
      '<p id="a">Alpha DELETE A</p><p id="b">DELETE B</p><p id="c">Keep</p>';
    let state = createState(html);
    let from = -1;
    let to = -1;
    state.doc.descendants((node, position) => {
      if (node.isText && node.text?.includes('DELETE A')) {
        from = position + node.text.indexOf('DELETE A');
      }
      if (node.isText && node.text?.includes('DELETE B')) {
        to = position + node.text.indexOf('DELETE B') + 'DELETE B'.length;
      }
    });

    state = state.apply(
      state.tr.setSelection(TextSelection.create(state.doc, from, to))
    );
    state = applyCompiled(state, state.tr.deleteSelection());
    const caret = state.selection.from;
    state = applyCompiled(state, state.tr.delete(caret - 2, caret - 1));
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="a">Alph </p><p id="c">Keep</p>'
    );

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: '<p id="a">Alpha </p><p id="c">Keep</p>',
    });

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html,
    });

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: '<p id="a">Alpha </p><p id="c">Keep</p>',
    });

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: '<p id="a">Alph </p><p id="c">Keep</p>',
    });
  });

  it('keeps distant text spans exact after a local structural edit in a large document', () => {
    const paragraphs = Array.from(
      { length: 240 },
      (_, index) => `<p id="p-${index}">Paragraph ${index}</p>`
    );
    let state = createState(paragraphs.join(''));
    let from = -1;
    let to = -1;
    state.doc.descendants((node, position) => {
      if (node.isText && node.text === 'Paragraph 120') {
        from = position + 'Paragraph '.length;
      }
      if (node.isText && node.text === 'Paragraph 121') {
        to = position + node.text.length;
      }
    });
    state = state.apply(
      state.tr.setSelection(TextSelection.create(state.doc, from, to))
    );
    state = applyCompiled(state, state.tr.deleteSelection());

    const sourceState = getLunarSourceState(state)!;
    const distantText = Array.from(sourceState.document.nodes.values()).find(
      (node) => node.kind === 'text' && node.value === 'Paragraph 239'
    );
    const distantSpan = getLunarSourceTextSpans(sourceState.sourceMap).find(
      (span) =>
        span.sourceKey === distantText?.key &&
        span.sourceTo === distantText.value.length &&
        span.exact
    );
    expect(distantSpan).toBeDefined();
    state = applyCompiled(state, state.tr.insertText('!', distantSpan!.pmTo));

    const expected = [...paragraphs];
    expected.splice(120, 2, '<p id="p-120">Paragraph </p>');
    expected[expected.length - 1] = '<p id="p-239">Paragraph 239!</p>';
    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      html: expected.join(''),
    });
  });

  it('continues with exact text compilation after a structural merge', () => {
    let state = createState('<p>One</p><p>Two</p>');
    const boundary = state.doc.firstChild!.nodeSize;
    state = applyCompiled(state, closeHistory(state.tr.join(boundary)));
    const span = getLunarSourceTextSpans(
      getLunarSourceState(state)!.sourceMap
    ).find((candidate) => candidate.exact)!;

    state = applyCompiled(state, state.tr.insertText('X', span.pmTo));

    expect(getLunarSourceSnapshot(state)?.html).toBe('<p>OneTwoX</p>');
  });
});
