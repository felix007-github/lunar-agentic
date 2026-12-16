import assert from 'node:assert/strict';
import { after, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const vite = await createServer({
  resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
  appType: 'custom', configFile: false, logLevel: 'error',
  esbuild: { jsx: 'automatic' },
  optimizeDeps: { noDiscovery: true },
  root: fileURLToPath(new URL('..', import.meta.url)),
  server: { middlewareMode: true, ws: false, watch: null },
});
after(() => vite.close());
const { MarkdownMessage } = await vite.ssrLoadModule('/src/components/markdown/MarkdownMessage.tsx');
const { prepareMessageMarkdown } = await vite.ssrLoadModule('/src/utils/markdown/markdown-content.ts');
const render = (text, streaming = false) => renderToStaticMarkup(createElement(MarkdownMessage, { text, streaming }));

test('renders headings, emphasis, lists, quotations, tables and fenced code', () => {
  const html = render('# Heading\n\n**Bold** and *italic* and ~~deleted~~\n\n- One\n- Two\n\n> Quote\n\n| Name | Value |\n| --- | --- |\n| A | B |\n\n```ts\nconst x = 1;\n```');
  for (const expected of ['<h1>Heading</h1>', '<strong>Bold</strong>', '<em>italic</em>', '<del>deleted</del>',
    '<ul>', '<li>One</li>', '<blockquote>', '<table>', '<th>Name</th>', '<td>B</td>', '<pre><code class="language-ts">']) {
    assert.ok(html.includes(expected), expected);
  }
});

test('formats incomplete bold/italic/code while streaming without changing final literal Markdown', () => {
  assert.match(render('Hello **world', true), /<strong>world<\/strong>/);
  assert.match(render('Hello *world', true), /<em>world<\/em>/);
  assert.match(render('Use `code', true), /<code>code<\/code>/);
  assert.match(render('```js\nconst a = 1;', true), /<pre><code class="language-js">const a = 1;/);
  assert.doesNotMatch(render('Hello **world'), /<strong>/);
  const source = 'Hello **world';
  prepareMessageMarkdown(source, true);
  assert.equal(source, 'Hello **world');
});

test('keeps incomplete links noninteractive until their destination is complete', () => {
  assert.doesNotMatch(render('[Guide](https://exam', true), /<a /);
  assert.match(render('[Guide](https://example.com)', true), /href="https:\/\/example.com"/);
});

test('preserves all existing formula delimiters and literal currency inside Markdown', () => {
  const text = String.raw`**Math**: \(x_i^2\), $y_i$, $$z^2$$ and \[\frac{1}{2}\]. Cost: $5 and $10.`;
  for (const streaming of [false, true]) {
    const html = render(text, streaming);
    assert.match(html, /<strong>Math<\/strong>/);
    for (const latex of ['x_i^2', 'y_i', 'z^2', '\\frac{1}{2}']) assert.ok(html.includes(`data-latex="${latex}"`), latex);
    assert.equal((html.match(/data-latex=/g) || []).length, 4);
    assert.equal((html.match(/ai-math-live--block/g) || []).length, 2);
    assert.ok(html.includes('Cost: $5 and $10.'));
  }
});

test('math and formatting syntax inside code stays literal, including unfinished spans and fences', () => {
  const cases = [
    '`$x_i$ **literal**`',
    '```latex\n\\(x_i\\) **literal**\n```',
    '~~~latex\n$$x_i$$\n~~~',
    '    $x_i$ **literal**',
    '`$x_i$ **literal**',
    '```latex\n\\(x_i\\) **literal**',
  ];
  for (const source of cases) {
    const html = render(source, true);
    assert.doesNotMatch(html, /data-latex=|<strong>/, source);
    assert.match(html, /<code/, source);
    assert.ok(html.includes('x_i'), source);
  }
});

test('literal formula token text cannot be mistaken for an inserted formula', () => {
  const html = render('`ai-formula-0` and $x$');
  assert.match(html, /<code>ai-formula-0<\/code>/);
  assert.equal((html.match(/data-latex=/g) || []).length, 1);
});

test('HTML is escaped, unsafe links have no href, and images do not create automatic requests', () => {
  const html = render('<script>alert(1)</script>\n\n<img src="x" onerror="alert(1)">\n\n[Bad](javascript:alert%281%29)\n\n![Alt text](https://example.test/image.png)\n\n[Good](https://example.com)');
  assert.doesNotMatch(html, /<script|<img|href="javascript:|src="https:/);
  assert.ok(html.includes('Alt text'));
  assert.match(html, /<a href="https:\/\/example.com" target="_blank" rel="noopener noreferrer">Good<\/a>/);
});

test('formula adaptation leaves link destinations and escaped delimiters intact', () => {
  const html = render(String.raw`[Guide](https://example.com/$part$) and \$5; \(x\)`);
  assert.match(html, /href="https:\/\/example.com\/\$part\$"/);
  assert.equal((html.match(/data-latex=/g) || []).length, 1);
  assert.ok(html.includes('$5'));
});
