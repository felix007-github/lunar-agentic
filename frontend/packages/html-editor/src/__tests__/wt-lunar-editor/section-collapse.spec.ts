// @ts-nocheck
import { Schema } from 'prosemirror-model';
import { EditorState } from 'prosemirror-state';
import { EditorView } from 'prosemirror-view';
import { createAiEditorContext } from '../../components/wt-lunar-editor/core/ai';
import { createLunarDecorationsPlugin } from '../../components/wt-lunar-editor/core/decorations';
import { projectLunarHtml } from '../../components/wt-lunar-editor/core/schema';
import { createLunarSourceMapPlugin } from '../../components/wt-lunar-editor/core/source';

function findDirectChild(element, selector) {
  return Array.from(element?.querySelectorAll(selector) || [])
    .find((candidate) => candidate.parentElement === element);
}

describe('lunar editor section collapse controls', () => {
  it('renders two controls and toggles the section without changing its content', () => {
    const schema = new Schema({
      nodes: {
        doc: { content: 'section+' },
        section: {
          attrs: { htmlAttrs: { default: {} } },
          content: 'paragraph+',
          toDOM: (node) => ['div', node.attrs.htmlAttrs, 0],
        },
        paragraph: {
          content: 'text*',
          toDOM: () => ['p', 0],
        },
        text: {},
      },
    });
    const doc = schema.node('doc', undefined, [
      schema.node('section', { htmlAttrs: { 'data-type': 'basic_info' } }, [
        schema.node('paragraph', undefined, schema.text('Alpha')),
      ]),
    ]);
    const mount = document.createElement('div');
    document.body.append(mount);
    const view = new EditorView(mount, {
      state: EditorState.create({
        doc,
        plugins: [createLunarDecorationsPlugin()],
      }),
    });
    const section = mount.querySelector<HTMLElement>('[data-type="basic_info"]');
    let header = section?.querySelector<HTMLElement>('.collapse-header');
    let controls = header?.querySelectorAll<HTMLButtonElement>('button');

    expect(header?.textContent).toBe('Basic Info');
    expect(controls).toHaveLength(2);
    expect(header?.classList.contains('collapsed')).toBe(false);

    controls?.[1].click();
    let activeSection = mount.querySelector<HTMLElement>(
      '[data-type="basic_info"]',
    );
    header = activeSection?.querySelector<HTMLElement>('.collapse-header');
    controls = header?.querySelectorAll<HTMLButtonElement>('button');
    expect(activeSection?.classList.contains('tag-active')).toBe(true);
    expect(header?.classList.contains('collapsed')).toBe(false);
    expect(controls?.[1].getAttribute('aria-pressed')).toBe('true');
    expect(view.state.selection.empty).toBe(true);

    controls?.[0].click();
    header = section?.querySelector<HTMLElement>('.collapse-header');
    controls = header?.querySelectorAll<HTMLButtonElement>('button');
    expect(header?.classList.contains('collapsed')).toBe(true);
    expect(header?.nextElementSibling?.tagName).toBe('P');
    expect(controls?.[0].getAttribute('aria-expanded')).toBe('false');
    expect(view.state.doc.textContent).toBe('Alpha');

    controls?.[0].click();
    header = section?.querySelector<HTMLElement>('.collapse-header');
    controls = header?.querySelectorAll<HTMLButtonElement>('button');
    expect(header?.classList.contains('collapsed')).toBe(false);
    expect(controls?.[0].getAttribute('aria-expanded')).toBe('true');

    controls?.[1].click();
    activeSection = mount.querySelector<HTMLElement>(
      '[data-type="basic_info"]',
    );
    expect(activeSection?.classList.contains('tag-active')).toBe(false);
    expect(view.state.selection.empty).toBe(true);

    view.destroy();
    mount.remove();
  });

  it('renders nested data-type labels inside their ProseMirror nodes', () => {
    const projection = projectLunarHtml(
      '<p>Before <span data-type="changedText" data-anno=\'{"action":"added"}\'>After</span></p>',
    );
    const mount = document.createElement('div');
    document.body.append(mount);
    const view = new EditorView(mount, {
      state: EditorState.create({
        doc: projection.doc,
        plugins: [
          createLunarSourceMapPlugin({
            document: projection.sourceDocument,
            sourceMap: projection.sourceMap,
          }),
          createLunarDecorationsPlugin(),
        ],
      }),
    });
    const changedText = mount.querySelector<HTMLElement>(
      '[data-type="changedText"]',
    );
    const typeLabel = findDirectChild(
      changedText,
      '.data-type-tag--inline.ProseMirror-widget',
    );

    expect(typeLabel?.textContent).toBe('Changedtext');
    expect(typeLabel?.contentEditable).toBe('false');
    expect(typeLabel?.parentElement).toBe(changedText);

    view.destroy();
    mount.remove();
  });

  it('renders nested block data-type labels with the block tag variant', () => {
    const projection = projectLunarHtml(
      '<div data-type="appendices"><div data-type="appendix"><h1>SCHEDULE 1</h1></div></div>',
    );
    const mount = document.createElement('div');
    document.body.append(mount);
    const view = new EditorView(mount, {
      state: EditorState.create({
        doc: projection.doc,
        plugins: [
          createLunarSourceMapPlugin({
            document: projection.sourceDocument,
            sourceMap: projection.sourceMap,
          }),
          createLunarDecorationsPlugin(),
        ],
      }),
    });
    const appendix = mount.querySelector<HTMLElement>('[data-type="appendix"]');
    const typeLabel = findDirectChild(
      appendix,
      '.data-type-tag--block.ProseMirror-widget',
    );

    expect(typeLabel?.textContent).toBe('Appendix');
    expect(typeLabel?.parentElement).toBe(appendix);
    expect(typeLabel?.closest('.collapse-header')).toBeNull();

    typeLabel?.click();
    let activeAppendix = mount.querySelector<HTMLElement>(
      '[data-type="appendix"]',
    );
    let activeLabel = findDirectChild(
      activeAppendix,
      '.data-type-tag--block.ProseMirror-widget',
    );
    expect(activeAppendix?.classList.contains('tag-active')).toBe(true);
    expect(activeLabel?.getAttribute('aria-pressed')).toBe('true');
    expect(view.state.selection.empty).toBe(true);
    expect(createAiEditorContext(view.state)).toEqual(expect.objectContaining({
      ok: true,
      value: expect.objectContaining({
        context: expect.objectContaining({
          selection: expect.objectContaining({
            kind: 'node',
            expectedKind: 'element',
            expectedTagName: 'div',
          }),
          editCandidates: [expect.objectContaining({
            tagName: 'h1',
            text: 'SCHEDULE 1',
          })],
          editCandidatesTruncated: false,
        }),
      }),
    }));

    activeLabel?.click();
    activeAppendix = mount.querySelector<HTMLElement>('[data-type="appendix"]');
    activeLabel = findDirectChild(
      activeAppendix,
      '.data-type-tag--block.ProseMirror-widget',
    );
    expect(activeAppendix?.classList.contains('tag-active')).toBe(false);
    expect(activeLabel?.getAttribute('aria-pressed')).toBe('false');

    view.destroy();
    mount.remove();
  });

  it('exposes each editable child of an active container as a node-scoped candidate', () => {
    const projection = projectLunarHtml([
      '<div data-type="case_summary">',
      '<div data-type="material_facts"><ul>',
      '<li>First material fact.</li>',
      '<li>Second material fact.</li>',
      '</ul></div>',
      '</div>',
    ].join(''));
    const mount = document.createElement('div');
    document.body.append(mount);
    const view = new EditorView(mount, {
      state: EditorState.create({
        doc: projection.doc,
        plugins: [
          createLunarSourceMapPlugin({
            document: projection.sourceDocument,
            sourceMap: projection.sourceMap,
          }),
          createLunarDecorationsPlugin(),
        ],
      }),
    });
    const materialFacts = mount.querySelector<HTMLElement>(
      '[data-type="material_facts"]',
    );
    const typeLabel = findDirectChild(
      materialFacts,
      '.data-type-tag--block.ProseMirror-widget',
    );

    typeLabel?.click();
    expect(view.state.selection.empty).toBe(true);
    const result = createAiEditorContext(view.state);
    expect(result).toEqual(expect.objectContaining({
      ok: true,
      value: expect.objectContaining({
        context: expect.objectContaining({
          selection: expect.objectContaining({ kind: 'node' }),
          editCandidates: [
            expect.objectContaining({
              tagName: 'li',
              text: 'First material fact.',
            }),
            expect.objectContaining({
              tagName: 'li',
              text: 'Second material fact.',
            }),
          ],
          editCandidatesTruncated: false,
        }),
      }),
    }));

    view.destroy();
    mount.remove();
  });
});
