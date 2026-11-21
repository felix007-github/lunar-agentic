// @ts-nocheck
import {
  closeHistory,
  history,
  redo,
  undo,
  EditorState,
  TextSelection,
} from '@mache-hangar/lunar-editor-core/pm';
import {
  projectLunarHtml,
  serializeLunarFragment,
} from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  findChangedLunarSourceUnit,
  findLunarSourceElementRange,
  getLunarSourceTextSpans,
  getLunarSourceSnapshot,
  getLunarSourceState,
  getSourceNodeMapOverlayDepth,
  getSourceMutationSteps,
} from '../../runtime/source/index';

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

function findNodePosition(state: EditorState, nodeType: string) {
  let result = -1;
  state.doc.descendants((node, position) => {
    if (node.type.name === nodeType) {
      result = position;
      return false;
    }
    return undefined;
  });
  expect(result).toBeGreaterThanOrEqual(0);
  return result;
}

function compile(state: EditorState, transaction) {
  return compileLunarSourceTransaction(state, transaction);
}

function applyCompiled(state: EditorState, transaction) {
  return state.apply(compile(state, transaction));
}

function runHistoryCommand(state: EditorState, command: typeof undo) {
  let nextState: EditorState | undefined;
  const handled = command(state, (transaction) => {
    nextState = state.apply(compile(state, transaction));
  });
  expect(handled).toBe(true);
  expect(nextState).toBeDefined();
  return nextState!;
}

describe('source unit transaction compiler', () => {
  it('canonicalizes the edited paragraph and preserves an untouched sibling byte-for-byte', () => {
    const html = [
      "<p data-x = '1'>A&nbsp;<b data-y='2'>Beta</b></p>",
      "\n<p data-x = 'keep'>Keep&nbsp;Me</p>",
    ].join('');
    let state = createState(html);
    expect(state.doc.textContent.charCodeAt(1)).toBe(160);
    const serialized = serializeLunarFragment(state.doc.content);
    expect(serialized.charCodeAt(serialized.indexOf('A') + 1)).toBe(160);
    const position = findTextPosition(state, 'Beta', 2);
    const transaction = compile(state, state.tr.delete(position, position + 1));
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];

    expect(sourceStep).toBeDefined();
    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);

    expect(getLunarSourceSnapshot(state)).toMatchObject({
      status: 'synchronized',
      sourceRevision: 1,
      html:
        '<p data-x="1">A\u00a0<b data-y="2">Bea</b></p>' +
        "\n<p data-x = 'keep'>Keep&nbsp;Me</p>",
    });
    expect(
      Array.from(getLunarSourceState(state)!.document.nodes.values()).some(
        (node) => node.kind === 'text' && node.value === 'Beta'
      )
    ).toBe(false);
  });

  it('canonicalizes a heading through the same SourceUnit path', () => {
    let state = createState(
      "<h2 data-kind = 'title'>Heading</h2><p data-x = '1'>Keep</p>"
    );
    const position = findTextPosition(state, 'Heading', 'Heading'.length);

    state = applyCompiled(state, state.tr.insertText('!', position));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<h2 data-kind="title">Heading!</h2><p data-x = \'1\'>Keep</p>'
    );
  });

  it('keeps using unit serialization across consecutive edits', () => {
    let state = createState("<p data-x = '1'>Beta</p>");
    let position = findTextPosition(state, 'Beta', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.delete(position, position + 1))
    );

    position = findTextPosition(state, 'Bea', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.insertText('X', position))
    );

    expect(getLunarSourceSnapshot(state)?.html).toBe('<p data-x="1">BeXa</p>');
  });

  it('undoes and redoes the canonical SourceUnit with the ProseMirror history event', () => {
    const html = "<p data-x = '1'>Beta</p><p>Keep</p>";
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.delete(position, position + 1))
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p data-x="1">Bea</p><p>Keep</p>'
    );

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    expect(state.doc.textContent).toBe('BetaKeep');

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p data-x="1">Bea</p><p>Keep</p>'
    );
    expect(state.doc.textContent).toBe('BeaKeep');
  });

  it('uses the source-range fallback when a unit contains an HTML comment', () => {
    const html = "<p data-x = '1'>A<!--keep-->Beta</p><p>Keep</p>";
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 1);
    const transaction = compile(state, state.tr.insertText('X', position));
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];

    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<p data-x = '1'>A<!--keep-->BXeta</p><p>Keep</p>"
    );
  });

  it('canonicalizes one direct-content list item without rewriting its list or sibling', () => {
    const html = [
      "<ol data-x = '1'>",
      "<li data-y = '2'>A&nbsp;<b data-z='3'>Beta</b></li>",
      "<li data-y = 'keep'>Keep&nbsp;Me</li>",
      '</ol>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    const transaction = compile(state, state.tr.delete(position, position + 1));
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];

    expect(
      findChangedLunarSourceUnit(state.tr.delete(position, position + 1))
    ).toMatchObject({
      nodeType: 'list_item',
    });
    expect(sourceStep).toBeDefined();
    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);

    const snapshot = getLunarSourceSnapshot(state);
    expect(snapshot?.html).toBe(
      "<ol data-x = '1'>" +
        '<li data-y="2">A\u00a0<b data-z="3">Bea</b></li>' +
        "<li data-y = 'keep'>Keep&nbsp;Me</li>" +
        '</ol>'
    );
    expect(snapshot?.html).not.toContain(
      'data-lunar-generated-container-paragraph'
    );
    expect(snapshot?.html).not.toContain('<p>');
    expect(
      Array.from(getLunarSourceState(state)!.document.nodes.values()).some(
        (node) => node.kind === 'text' && node.value === 'Beta'
      )
    ).toBe(false);
  });

  it('keeps using list-item serialization across consecutive direct-content edits', () => {
    let state = createState(
      "<ul data-x = '1'><li data-y = '2'>Beta</li><li>Keep</li></ul>"
    );
    let position = findTextPosition(state, 'Beta', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.delete(position, position + 1))
    );

    position = findTextPosition(state, 'Bea', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.insertText('X', position))
    );

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<ul data-x = \'1\'><li data-y="2">BeXa</li><li>Keep</li></ul>'
    );
  });

  it('prefers an explicit paragraph over its list item as the smaller SourceUnit', () => {
    const html = [
      "<ol data-list = '1'><li data-item = '2'>",
      "<p data-p = '3'>Beta</p>",
      "<p data-keep = '1'>Keep</p>",
      '</li></ol>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    const rawTransaction = state.tr.delete(position, position + 1);

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'paragraph',
    });
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<ol data-list = '1'><li data-item = '2'>" +
        '<p data-p="3">Bea</p>' +
        "<p data-keep = '1'>Keep</p>" +
        '</li></ol>'
    );
  });

  it('does not combine a cross-list-item join into one SourceUnit', () => {
    const html =
      "<ol id='list'><li id='a'>One</li><li id='b'>Two</li><li id='c'>Keep</li></ol>";
    let state = createState(html);
    const listItemPositions = [];
    state.doc.descendants((node, position) => {
      if (node.type.name === 'list_item') {
        listItemPositions.push(position);
      }
    });
    const rawTransaction = closeHistory(state.tr.join(listItemPositions[1]));

    expect(findChangedLunarSourceUnit(rawTransaction)).toBeUndefined();
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<ol id='list'><li id='a'>OneTwo</li><li id='c'>Keep</li></ol>"
    );
  });

  it('undoes and redoes a canonical direct-content list item', () => {
    const html =
      "<ol data-x = '1'><li data-y = '2'>Beta</li><li>Keep</li></ol>";
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.delete(position, position + 1))
    );
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<ol data-x = \'1\'><li data-y="2">Bea</li><li>Keep</li></ol>'
    );

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    expect(state.doc.textContent).toBe('BetaKeep');

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<ol data-x = \'1\'><li data-y="2">Bea</li><li>Keep</li></ol>'
    );
    expect(state.doc.textContent).toBe('BeaKeep');
  });

  it('uses the source-range fallback when a list item contains a comment', () => {
    const html = "<ol><li data-x = '1'>A<!--keep-->Beta</li><li>Keep</li></ol>";
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 1);
    const transaction = compile(state, state.tr.insertText('X', position));
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];

    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<ol><li data-x = '1'>A<!--keep-->BXeta</li><li>Keep</li></ol>"
    );
  });

  it('canonicalizes one direct-content table cell without rewriting its table row or sibling', () => {
    const html = [
      "<table data-t = '1'><tbody data-b = '1'><tr data-r = '1'>",
      "<td data-x = '1'>A&nbsp;<b data-y='2'>Beta</b></td>",
      "<td data-x = 'keep'>Keep&nbsp;Me</td>",
      '</tr></tbody></table>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    const rawTransaction = state.tr.delete(position, position + 1);

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'table_cell',
    });
    const transaction = compile(state, rawTransaction);
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];
    expect(sourceStep).toBeDefined();
    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);

    const snapshot = getLunarSourceSnapshot(state);
    expect(snapshot?.html).toBe(
      "<table data-t = '1'><tbody data-b = '1'><tr data-r = '1'>" +
        '<td data-x="1">A\u00a0<b data-y="2">Bea</b></td>' +
        "<td data-x = 'keep'>Keep&nbsp;Me</td>" +
        '</tr></tbody></table>'
    );
    expect(snapshot?.html).not.toContain(
      'data-lunar-generated-container-paragraph'
    );
    expect(snapshot?.html).not.toContain('<p>');
    expect(
      Array.from(getLunarSourceState(state)!.document.nodes.values()).some(
        (node) => node.kind === 'text' && node.value === 'Beta'
      )
    ).toBe(false);
  });

  it('canonicalizes a direct-content table header through the same SourceUnit path', () => {
    const html = [
      "<table><thead data-h = '1'><tr>",
      "<th scope = 'col'>Heading</th><th>Keep</th>",
      '</tr></thead></table>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Heading', 'Heading'.length);
    const rawTransaction = state.tr.insertText('!', position);

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'table_header',
    });
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<table><thead data-h = '1'><tr>" +
        '<th scope="col">Heading!</th><th>Keep</th>' +
        '</tr></thead></table>'
    );
  });

  it('keeps using table-cell serialization across consecutive direct-content edits', () => {
    let state = createState(
      "<table><tbody><tr><td data-x = '1'>Beta</td><td>Keep</td></tr></tbody></table>"
    );
    let position = findTextPosition(state, 'Beta', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.delete(position, position + 1))
    );

    position = findTextPosition(state, 'Bea', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.insertText('X', position))
    );

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<table><tbody><tr><td data-x="1">BeXa</td><td>Keep</td></tr></tbody></table>'
    );
  });

  it('prefers an explicit paragraph over its table cell as the smaller SourceUnit', () => {
    const html = [
      "<table><tbody><tr><td data-cell = '1'>",
      "<p data-p = '2'>Beta</p>",
      "<p data-keep = '1'>Keep</p>",
      '</td></tr></tbody></table>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    const rawTransaction = state.tr.delete(position, position + 1);

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'paragraph',
    });
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<table><tbody><tr><td data-cell = '1'>" +
        '<p data-p="2">Bea</p>' +
        "<p data-keep = '1'>Keep</p>" +
        '</td></tr></tbody></table>'
    );
  });

  it('does not combine a cross-cell join into one SourceUnit', () => {
    const html = [
      "<table id='table'><tbody><tr id='row'>",
      "<td id='a'>One</td><td id='b'>Two</td><td id='c'>Keep</td>",
      '</tr></tbody></table>',
    ].join('');
    let state = createState(html);
    const cellPositions = [];
    state.doc.descendants((node, position) => {
      if (node.type.name === 'table_cell') {
        cellPositions.push(position);
      }
    });
    const rawTransaction = closeHistory(state.tr.join(cellPositions[1]));

    expect(findChangedLunarSourceUnit(rawTransaction)).toBeUndefined();
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<table id='table'><tbody><tr id='row'>" +
        "<td id='a'>OneTwo</td><td id='c'>Keep</td>" +
        '</tr></tbody></table>'
    );
  });

  it('undoes and redoes a canonical direct-content table cell', () => {
    const html = [
      "<table data-t = '1'><tbody><tr>",
      "<td data-x = '1'>Beta</td><td>Keep</td>",
      '</tr></tbody></table>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    state = applyCompiled(
      state,
      closeHistory(state.tr.delete(position, position + 1))
    );
    const canonical = [
      "<table data-t = '1'><tbody><tr>",
      '<td data-x="1">Bea</td><td>Keep</td>',
      '</tr></tbody></table>',
    ].join('');
    expect(getLunarSourceSnapshot(state)?.html).toBe(canonical);

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    expect(state.doc.textContent).toBe('BetaKeep');

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(canonical);
    expect(state.doc.textContent).toBe('BeaKeep');
  });

  it('uses the source-range fallback when a table cell contains a comment', () => {
    const html = [
      '<table><tbody><tr>',
      "<td data-x = '1'>A<!--keep-->Beta</td><td>Keep</td>",
      '</tr></tbody></table>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 1);
    const transaction = compile(state, state.tr.insertText('X', position));
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];

    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<table><tbody><tr>' +
        "<td data-x = '1'>A<!--keep-->BXeta</td><td>Keep</td>" +
        '</tr></tbody></table>'
    );
  });

  it('canonicalizes a block math atom without rewriting its sibling', () => {
    const html = [
      "<p id='formula' data-extra = '1' data-type=\"math\" ",
      'data-display="block" data-latex="x^2"></p>',
      "<p data-keep = '1'>Keep</p>",
    ].join('');
    let state = createState(html);
    const position = findNodePosition(state, 'math_block');
    const node = state.doc.nodeAt(position)!;
    const rawTransaction = state.tr.setNodeMarkup(position, undefined, {
      ...node.attrs,
      latex: 'y^2',
    });

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'math_block',
      pmFrom: position,
    });
    const transaction = compile(state, rawTransaction);
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];
    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p id="formula" data-extra="1" data-type="math" ' +
        'data-display="block" data-latex="y^2"></p>' +
        "<p data-keep = '1'>Keep</p>"
    );
  });

  it('canonicalizes only an inline math atom inside an otherwise untouched paragraph', () => {
    const html = [
      "<p data-p = '1'>Before ",
      '<span data-x = \'1\' data-type="math" data-display="inline" data-latex="x^2"></span>',
      ' after</p>',
      "<p data-keep = '1'>Keep</p>",
    ].join('');
    let state = createState(html);
    const position = findNodePosition(state, 'math_inline');
    const node = state.doc.nodeAt(position)!;
    const rawTransaction = state.tr.setNodeMarkup(position, undefined, {
      ...node.attrs,
      latex: 'x^3',
    });

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'math_inline',
      pmFrom: position,
    });
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<p data-p = '1'>Before " +
        '<span data-x="1" data-type="math" data-display="inline" data-latex="x^3"></span>' +
        ' after</p>' +
        "<p data-keep = '1'>Keep</p>"
    );
  });

  it('undoes and redoes a canonical math attribute update', () => {
    const html = [
      '<p id="formula" data-type="math" data-display="block" data-latex="x"></p>',
      '<p>Keep</p>',
    ].join('');
    let state = createState(html);
    const position = findNodePosition(state, 'math_block');
    const node = state.doc.nodeAt(position)!;
    state = applyCompiled(
      state,
      closeHistory(
        state.tr.setNodeMarkup(position, undefined, {
          ...node.attrs,
          latex: 'y',
        })
      )
    );
    const canonical = [
      '<p id="formula" data-type="math" data-display="block" data-latex="y"></p>',
      '<p>Keep</p>',
    ].join('');
    expect(getLunarSourceSnapshot(state)?.html).toBe(canonical);

    state = runHistoryCommand(state, undo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(html);
    expect(state.doc.firstChild?.attrs.latex).toBe('x');

    state = runHistoryCommand(state, redo);
    expect(getLunarSourceSnapshot(state)?.html).toBe(canonical);
    expect(state.doc.firstChild?.attrs.latex).toBe('y');
  });

  it('keeps a preserved section as a wrapper and selects its nested paragraph unit', () => {
    const html = [
      "<section data-section = '1'>",
      "<p data-p = '1'>Beta</p>",
      "<p data-keep = '1'>Keep</p>",
      '</section>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    const rawTransaction = state.tr.delete(position, position + 1);

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'paragraph',
    });
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<section data-section = '1'>" +
        '<p data-p="1">Bea</p>' +
        "<p data-keep = '1'>Keep</p>" +
        '</section>'
    );
  });

  it('falls back safely for direct text edits inside inline review markup', () => {
    const html = [
      "<p data-p = '1'>A ",
      "<add data-review = '1'>Beta</add>",
      ' tail</p><p>Keep</p>',
    ].join('');
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    const rawTransaction = state.tr.delete(position, position + 1);

    expect(findChangedLunarSourceUnit(rawTransaction)).toBeUndefined();
    const transaction = compile(state, rawTransaction);
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];
    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      "<p data-p = '1'>A <add data-review = '1'>Bea</add> tail</p><p>Keep</p>"
    );
  });

  it('does not treat a page marker as the SourceUnit for an adjacent paragraph edit', () => {
    const marker = [
      '<!-- page_number: 50 -->',
      '<div id="html-page-section-50" class="html-page-section html-page-marker" ',
      'data-page-number="50" contenteditable="false">Page 50</div>',
    ].join('');
    const html = marker + "<p data-p = '1'>Beta</p><p>Keep</p>";
    let state = createState(html);
    const position = findTextPosition(state, 'Beta', 2);
    const rawTransaction = state.tr.delete(position, position + 1);

    expect(findChangedLunarSourceUnit(rawTransaction)).toMatchObject({
      nodeType: 'paragraph',
    });
    state = state.apply(compile(state, rawTransaction));

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      marker + '<p data-p="1">Bea</p><p>Keep</p>'
    );
  });

  it('defers distant SourceMap position updates and reuses unchanged binding objects', () => {
    const paragraphs = Array.from(
      { length: 240 },
      (_, index) => `<p id="p-${index}">Paragraph ${index}</p>`
    );
    let state = createState(paragraphs.join(''));
    const initialSourceState = getLunarSourceState(state)!;
    const distantText = Array.from(
      initialSourceState.document.nodes.values()
    ).find((node) => node.kind === 'text' && node.value === 'Paragraph 239');
    const distantElement = Array.from(
      initialSourceState.document.nodes.values()
    ).find(
      (node) =>
        node.kind === 'element' &&
        node.attributes.some(
          (attribute) => attribute.name === 'id' && attribute.value === 'p-239'
        )
    );
    const initialSpan = initialSourceState.sourceMap.textSpans.find(
      (span) => span.sourceKey === distantText?.key
    )!;
    const initialElement = initialSourceState.sourceMap.elements.find(
      (element) => element.sourceKey === distantElement?.key
    )!;
    const position = findTextPosition(
      state,
      'Paragraph 0',
      'Paragraph 0'.length
    );

    state = applyCompiled(state, state.tr.insertText('X', position));

    const nextMap = getLunarSourceState(state)!.sourceMap;
    const rawDistantSpan = nextMap.textSpans.find(
      (span) => span.sourceKey === distantText?.key
    );
    const rawDistantElement = nextMap.elements.find(
      (element) => element.sourceKey === distantElement?.key
    );
    const resolvedDistantSpan = getLunarSourceTextSpans(nextMap).find(
      (span) => span.sourceKey === distantText?.key
    );
    const resolvedDistantElement = findLunarSourceElementRange(
      nextMap,
      distantElement!.key
    );

    expect(nextMap.positionMaps?.length).toBeGreaterThan(0);
    expect(nextMap.elements).toBe(initialSourceState.sourceMap.elements);
    expect(nextMap.textSpans).toBe(initialSourceState.sourceMap.textSpans);
    expect(nextMap.subtreeReplacements).toHaveLength(1);
    expect(nextMap.subtreeReplacements![0].elements.length).toBeLessThan(10);
    expect(nextMap.subtreeReplacements![0].textSpans.length).toBeLessThan(10);
    expect(rawDistantSpan).toBe(initialSpan);
    expect(rawDistantElement).toBe(initialElement);
    expect(rawDistantSpan?.pmFrom).toBe(initialSpan.pmFrom);
    expect(resolvedDistantSpan).toMatchObject({
      pmFrom: initialSpan.pmFrom + 1,
      pmTo: initialSpan.pmTo + 1,
      exact: true,
    });
    expect(resolvedDistantElement).toMatchObject({
      pmFrom: initialElement.pmFrom + 1,
      pmTo: initialElement.pmTo + 1,
    });
  });

  it('continues editing a distant SourceUnit through accumulated position maps', () => {
    const paragraphs = Array.from(
      { length: 120 },
      (_, index) => `<p id="p-${index}">Paragraph ${index}</p>`
    );
    let state = createState(paragraphs.join(''));
    let position = findTextPosition(state, 'Paragraph 0', 'Paragraph 0'.length);
    state = applyCompiled(state, state.tr.insertText('X', position));

    position = findTextPosition(state, 'Paragraph 119', 'Paragraph 119'.length);
    state = applyCompiled(state, state.tr.insertText('!', position));

    const expected = [...paragraphs];
    expected[0] = '<p id="p-0">Paragraph 0X</p>';
    expected[119] = '<p id="p-119">Paragraph 119!</p>';
    expect(getLunarSourceSnapshot(state)?.html).toBe(expected.join(''));
    expect(
      getLunarSourceState(state)!.sourceMap.positionMaps?.length
    ).toBeGreaterThanOrEqual(2);
  });

  it('retains pending SourceUnit mappings when a local source-range fallback is needed', () => {
    const html = [
      "<p data-x = '1'>Alpha</p>",
      "<p data-y = '2'>A<!--keep-->Beta</p>",
    ].join('');
    let state = createState(html);
    const base = getLunarSourceState(state)!.sourceMap;
    let position = findTextPosition(state, 'Alpha', 'Alpha'.length);
    state = applyCompiled(state, state.tr.insertText('X', position));
    expect(
      getLunarSourceState(state)!.sourceMap.positionMaps?.length
    ).toBeGreaterThan(0);

    position = findTextPosition(state, 'Beta', 1);
    const transaction = compile(state, state.tr.insertText('X', position));
    const sourceStep = getSourceMutationSteps(transaction.steps)[0];
    expect(sourceStep.sourceMap).toBeDefined();
    state = state.apply(transaction);

    expect(getLunarSourceSnapshot(state)?.html).toBe(
      '<p data-x="1">AlphaX</p>' + "<p data-y = '2'>A<!--keep-->BXeta</p>"
    );
    const nextMap = getLunarSourceState(state)!.sourceMap;
    expect(nextMap.positionMaps).toHaveLength(2);
    expect(nextMap.subtreeReplacements).toHaveLength(2);
    expect(nextMap.elements).toBe(base.elements);
    expect(nextMap.textSpans).toBe(base.textSpans);
  });

  it('keeps every consecutively typed space and advances the caret once', () => {
    let state = createState('<p id="line">Alpha Beta</p>');
    const positionAfterSpace = findTextPosition(state, ' Beta', 1);
    state = state.apply(
      state.tr.setSelection(TextSelection.create(state.doc, positionAfterSpace))
    );

    for (let inserted = 1; inserted <= 4; inserted += 1) {
      const spaces = ' '.repeat(inserted + 1);
      const rawTransaction = state.tr.insertText(' ');
      expect(rawTransaction.doc.textContent).toBe(`Alpha${spaces}Beta`);
      expect(rawTransaction.selection.from).toBe(positionAfterSpace + inserted);

      const transaction = compile(state, rawTransaction);
      expect(transaction.doc.textContent).toBe(`Alpha${spaces}Beta`);
      expect(transaction.selection.from).toBe(positionAfterSpace + inserted);
      state = state.apply(transaction);
      expect(getLunarSourceSnapshot(state)?.html).toBe(
        `<p id="line">Alpha${spaces}Beta</p>`
      );
    }
  });

  it('bounds deferred SourceMap overlays by periodically materializing them', () => {
    let state = createState('<p>Alpha</p><p>Keep</p>');
    for (let index = 0; index < 65; index += 1) {
      const position = findTextPosition(state, 'Alpha', 'Alpha'.length);
      state = applyCompiled(state, state.tr.insertText('X', position));
    }

    const sourceMap = getLunarSourceState(state)!.sourceMap;
    expect(sourceMap.subtreeReplacements!.length).toBeLessThan(64);
    expect(sourceMap.positionMaps!.length).toBeLessThan(64);
    expect(
      getSourceNodeMapOverlayDepth(getLunarSourceState(state)!.document.nodes)
    ).toBeLessThan(64);
    expect(getLunarSourceSnapshot(state)?.html).toBe(
      `<p>Alpha${'X'.repeat(65)}</p><p>Keep</p>`
    );
  });
});
