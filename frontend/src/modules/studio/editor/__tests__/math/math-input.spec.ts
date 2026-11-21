// @ts-nocheck
import {
  type Transaction,
  EditorState,
  NodeSelection,
  type EditorView,
} from '@mache-hangar/lunar-editor-core/pm';
import { parseLunarHtml, projectLunarHtml } from '../../runtime/schema/index';
import {
  compileLunarSourceTransaction,
  createLunarSourceMapPlugin,
  exportLunarSourceHtml,
  getLunarSourceSnapshot,
} from '../../runtime/source/index';
import {
  insertBlockMathFromDollarInput,
  insertInlineMathFromDotDollarInput,
} from '@mache-hangar/lunar-editor-react/extensions/math';

function createView(html: string) {
  const projection = projectLunarHtml(html);
  let state = EditorState.create({
    doc: projection.doc,
    plugins: [
      createLunarSourceMapPlugin({
        document: projection.sourceDocument,
        sourceMap: projection.sourceMap,
      }),
    ],
  });

  const view = {
    get state() {
      return state;
    },
    dispatch(transaction: Transaction) {
      state = state.apply(compileLunarSourceTransaction(state, transaction));
    },
  } as EditorView;

  return view;
}

describe('block math dollar input', () => {
  it('replaces a paragraph containing only $$ and preserves its HTML attributes', () => {
    const baseHtml =
      '<p id="formula" class="source">$</p><p id="after">After</p>';
    const view = createView(baseHtml);

    expect(insertBlockMathFromDollarInput(view, 2, 2, '$')).toBe(true);

    const formula = view.state.doc.firstChild;
    expect(formula?.type.name).toBe('math_block');
    expect(formula?.attrs.htmlAttrs).toEqual({
      id: 'formula',
      class: 'source',
    });
    expect(formula?.attrs.latex).toBe('');
    expect(view.state.selection).toBeInstanceOf(NodeSelection);
    expect(getLunarSourceSnapshot(view.state)).toMatchObject({
      status: 'synchronized',
      diagnostics: [],
    });

    const template = document.createElement('template');
    template.innerHTML = exportLunarSourceHtml(view.state);
    const element = template.content.querySelector<HTMLElement>('#formula');

    expect(element?.tagName).toBe('P');
    expect(element?.dataset.type).toBe('math');
    expect(element?.dataset.display).toBe('block');
    expect(element?.dataset.latex).toBe('');
    expect(template.content.querySelector('#after')?.textContent).toBe('After');
  });

  it('does not replace paragraphs that contain other text', () => {
    const view = createView('<p id="price">Cost $</p>');
    const position = (view.state.doc.firstChild?.content.size || 0) + 1;

    expect(insertBlockMathFromDollarInput(view, position, position, '$')).toBe(
      false
    );
    expect(view.state.doc.firstChild?.type.name).toBe('paragraph');
    expect(view.state.doc.firstChild?.textContent).toBe('Cost $');
  });

  it('parses stored block formulas back into math nodes', () => {
    const doc = parseLunarHtml(
      '<p id="formula" data-type="math" data-display="block" data-latex="x^2 + y^2"></p>'
    );

    expect(doc.firstChild?.type.name).toBe('math_block');
    expect(doc.firstChild?.attrs.latex).toBe('x^2 + y^2');
    expect(doc.firstChild?.attrs.htmlAttrs).toEqual({ id: 'formula' });
  });
});

describe('inline math dollar-dot-dollar input', () => {
  it('replaces $.$ with an empty inline formula inside a paragraph', () => {
    const baseHtml = '<p id="line">Before $. after</p>';
    const view = createView(baseHtml);
    const inputPosition = 'Before $.'.length + 1;

    expect(
      insertInlineMathFromDotDollarInput(
        view,
        inputPosition,
        inputPosition,
        '$'
      )
    ).toBe(true);

    const paragraph = view.state.doc.firstChild;
    const formula = paragraph?.child(1);
    expect(paragraph?.type.name).toBe('paragraph');
    expect(formula?.type.name).toBe('math_inline');
    expect(formula?.attrs.latex).toBe('');
    expect(view.state.selection).toBeInstanceOf(NodeSelection);
    expect(getLunarSourceSnapshot(view.state)).toMatchObject({
      status: 'synchronized',
      diagnostics: [],
    });

    const template = document.createElement('template');
    template.innerHTML = exportLunarSourceHtml(view.state);
    const element = template.content.querySelector<HTMLElement>(
      '#line span[data-type="math"][data-display="inline"]'
    );

    expect(element?.dataset.latex).toBe('');
    expect(template.content.querySelector('#line')?.textContent).toBe(
      'Before  after'
    );
  });

  it('does not replace other dot-dollar text', () => {
    const view = createView('<p id="line">Before x.</p>');
    const inputPosition = 'Before x.'.length + 1;

    expect(
      insertInlineMathFromDotDollarInput(
        view,
        inputPosition,
        inputPosition,
        '$'
      )
    ).toBe(false);
    expect(view.state.doc.firstChild?.textContent).toBe('Before x.');
  });

  it('parses stored inline formulas back into math nodes', () => {
    const doc = parseLunarHtml(
      '<p id="line">Before <span data-type="math" data-display="inline" data-latex="x^2"></span> after</p>'
    );

    const formula = doc.firstChild?.child(1);
    expect(formula?.type.name).toBe('math_inline');
    expect(formula?.attrs.latex).toBe('x^2');
    expect(formula?.attrs.htmlAttrs).toEqual({});
  });
});
