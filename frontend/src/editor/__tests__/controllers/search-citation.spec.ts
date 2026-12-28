jest.mock('../../../services/search-api', () => ({ searchApi: {} }));

import { findContractCitationRange } from '../../../models/contract-citation';
import { LunarEditorController } from '../../runtime/controllers/lunar-editor-controller';

const highlightSelector = '[data-search-citation-highlight]';

describe('Search source citations in the rich editor', () => {
  let editor: LunarEditorController;
  let mount: HTMLElement;

  function open(content: string) {
    mount = document.createElement('div');
    document.body.append(mount);
    editor = new LunarEditorController();
    editor.hostEl = mount;
    editor.mountEl = mount;
    editor.content = content;
    editor.connect();
    return editor.view!.dom;
  }

  afterEach(() => {
    editor.dispose();
    mount.remove();
  });

  it('reveals the exact list item across inline citation and designator labels', async () => {
    const root = open(`
      <h3><span data-type="designator">VI</span> Conclusions</h3>
      <ul><li><p id="source-list-item"><span data-type="designator">(ii)</span> Apply the <span data-type="citation">Evidence Act</span> alongside the procedural code;</p></li></ul>
    `);
    const quote = '(ii) Apply the Evidence Act alongside the procedural code;';
    const scroll = jest.spyOn(HTMLElement.prototype, 'scrollIntoView');
    try {
      await expect(editor.revealTarget(root => findContractCitationRange(root, {
        quote, section: 'VI Conclusions', relatedQuotes: [],
      }))).resolves.toBe(true);
      const highlights = [...root.querySelectorAll(highlightSelector)];
      expect(highlights.map(node => node.textContent).join('')).toBe(quote);
      expect(highlights.every(node => node.closest('#source-list-item'))).toBe(true);
      expect(scroll.mock.instances).toContain(highlights[0]);
      expect(await editor.getHtml()).not.toContain('data-search-citation-highlight');
    } finally {
      scroll.mockRestore();
    }
  });

  it('highlights just the cited sentence and clears it after a document edit', async () => {
    const root = open('<h3>Views and Comments</h3><p>Prior sentence. Café reports offer <strong>evidence</strong> here. Next sentence.</p>');
    const quote = 'Cafe\u0301 reports offer evidence here.';
    await expect(editor.revealTarget(root => findContractCitationRange(root, {
      quote, section: 'Views and Comments', relatedQuotes: [],
    }))).resolves.toBe(true);
    expect([...root.querySelectorAll(highlightSelector)].map(node => node.textContent).join('')).toBe(quote.normalize());
    editor.view!.dispatch(editor.view!.state.tr.insertText('New ', 1));
    expect(root.querySelector(highlightSelector)).toBeNull();
  });

  it('does not mark a chapter heading when the quoted sentence is missing', async () => {
    const root = open('<h3>Conclusion</h3><p>Actual content.</p>');
    await expect(editor.revealTarget(root => findContractCitationRange(root, {
      quote: 'Missing source.', section: 'Conclusion', relatedQuotes: [],
    }))).resolves.toBe(false);
    expect(root.querySelector(highlightSelector)).toBeNull();
  });

  it('resolves duplicate quotes with the indexed source context', async () => {
    const root = open(`
      <h3>Conclusion</h3>
      <p>First context.</p><p id="duplicate">Same sentence.</p>
      <p>Second context.</p><p id="source">Same sentence.</p>
    `);
    const quote = 'Same sentence.';
    await expect(editor.revealTarget(root => findContractCitationRange(root, {
      quote, section: 'Conclusion', relatedQuotes: [],
      location: { before: 'Second context.', occurrence: 1, matchCount: 2 },
    }))).resolves.toBe(true);
    expect(root.querySelector(`#source ${highlightSelector}`)?.textContent).toBe(quote);
    expect(root.querySelector(`#duplicate ${highlightSelector}`)).toBeNull();
  });

  it('opens the original row for a citation displaying its headers and values', async () => {
    const root = open(`
      <h3>付款节点</h3>
      <table>
        <thead><tr><th>阶段</th><th>占比</th><th>金额</th></tr></thead>
        <tbody>
          <tr><td>项目启动</td><td>30%</td><td>二十四万元</td></tr>
          <tr><td>项目验收</td><td>30%</td><td>二十四万元</td></tr>
        </tbody>
      </table>
    `);
    await expect(editor.revealTarget(root => findContractCitationRange(root, {
      quote: '阶段：项目验收；占比：30%；金额：二十四万元',
      section: '付款节点',
      location: { quote: '项目验收', occurrence: 0, matchCount: 1 },
      relatedQuotes: [],
    }))).resolves.toBe(true);
    const highlight = root.querySelector(highlightSelector);
    expect(highlight?.textContent).toBe('项目验收');
    expect(highlight?.closest('tr')?.textContent).toContain('项目验收30%二十四万元');
  });
});
