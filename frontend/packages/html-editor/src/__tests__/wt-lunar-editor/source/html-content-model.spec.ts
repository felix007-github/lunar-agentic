// @ts-nocheck
import {
  isHtmlBlockElement,
  isHtmlInlineElement,
  projectLunarHtml,
  serializeLunarHtml,
} from '../../../components/wt-lunar-editor/core/schema';

describe('Lunar HTML content model', () => {
  it('classifies unknown elements from their direct block content', () => {
    const inline = document.createElement('custom-label');
    inline.textContent = 'Inline';
    const block = document.createElement('custom-card');
    block.innerHTML = '<p>Block</p>';

    expect(isHtmlInlineElement(inline)).toBe(true);
    expect(isHtmlBlockElement(inline)).toBe(false);
    expect(isHtmlBlockElement(block)).toBe(true);
    expect(isHtmlInlineElement(block)).toBe(false);
  });

  it('preserves mixed inline and block runs inside generic block elements', () => {
    const html = [
      '<custom-card id="card">',
      'Lead <custom-label>Alpha</custom-label>',
      '<p>Body</p>',
      'Tail',
      '</custom-card>',
    ].join('');
    const projection = projectLunarHtml(html);
    const card = projection.doc.firstChild!;

    expect(card.type.name).toBe('cnode_block');
    expect(card.childCount).toBe(3);
    expect(card.child(0).type.name).toBe('paragraph');
    expect(card.child(0).attrs.sourceKey).toBeNull();
    expect(card.child(0).child(1).type.name).toBe('cnode_inline');
    expect(card.child(1).type.name).toBe('paragraph');
    expect(card.child(2).type.name).toBe('paragraph');
    expect(serializeLunarHtml(projection.doc)).toBe(html);
  });

  it('preserves the V3 para alias as a paragraph SourceUnit', () => {
    const html = '<para data-kind="body">Text <b>bold</b></para>';
    const projection = projectLunarHtml(html);
    const paragraph = projection.doc.firstChild!;

    expect(paragraph.type.name).toBe('paragraph');
    expect(paragraph.attrs.localName).toBe('para');
    expect(paragraph.child(1).type.name).toBe('cnode_inline');
    expect(serializeLunarHtml(projection.doc)).toBe(html);
  });

  it('keeps list containers around their list items', () => {
    const html = [
      '<ol id="ordered"><li>One</li></ol>',
      '<p>PART I</p>',
      '<ul id="bullet"><li>Two</li></ul>',
    ].join('');
    const projection = projectLunarHtml(html);
    const orderedList = projection.doc.child(0);
    const bulletList = projection.doc.child(2);

    expect(orderedList.type.name).toBe('cnode_block');
    expect(orderedList.attrs.localName).toBe('ol');
    expect(orderedList.firstChild?.type.name).toBe('list_item');
    expect(bulletList.type.name).toBe('cnode_block');
    expect(bulletList.attrs.localName).toBe('ul');
    expect(bulletList.firstChild?.type.name).toBe('list_item');
    expect(serializeLunarHtml(projection.doc)).toBe(html);
  });

  it('projects unknown inline void elements as atoms', () => {
    const html = '<p>A<wbr data-kind="break">B<input type="text">C</p>';
    const projection = projectLunarHtml(html);
    const paragraph = projection.doc.firstChild!;

    expect(paragraph.child(1).type.name).toBe('cnode_inline_void');
    expect(paragraph.child(1).attrs.localName).toBe('wbr');
    expect(paragraph.child(3).type.name).toBe('cnode_inline_void');
    expect(paragraph.child(3).attrs.localName).toBe('input');
    expect(serializeLunarHtml(projection.doc)).toBe(html);
  });

  it('keeps dedicated void nodes ahead of generic fallbacks', () => {
    const projection = projectLunarHtml(
      '<p>A<br>B<img src="image.png">C</p><hr>',
    );
    const paragraph = projection.doc.firstChild!;

    expect(paragraph.child(1).type.name).toBe('hard_break');
    expect(paragraph.child(3).type.name).toBe('image');
    expect(projection.doc.lastChild?.type.name).toBe('horizontal_rule');
  });
});
