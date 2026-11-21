import test from 'node:test';
import assert from 'node:assert/strict';
import { renderMarkdown } from '../../src/modules/loop/lib/markdown.mjs';

test('renders headings, nested lists, quotes, tables and fenced code', () => {
  const result = renderMarkdown('# 标题\n\n## 小标题\n\n- 第一项\n  - 子项\n\n1. 步骤\n\n> 引用内容\n\n| 名称 | 作用 |\n| --- | --- |\n| Memory | 记忆 |\n\n```js\nconst value = "<tag>";\n```');
  for (const tag of ['h1', 'h2', 'ul', 'ol', 'blockquote', 'table', 'thead', 'tbody', 'pre']) {
    assert.match(result, new RegExp(`<${tag}[ >]`));
  }
  assert.match(result, /class="language-js"/);
  assert.match(result, /&lt;tag&gt;/);
});

test('escapes raw HTML and refuses executable link URLs', () => {
  const result = renderMarkdown('<script>alert(1)</script>\n<img src=x onerror=alert(1)>\n\n[bad](javascript:alert%281%29)');
  assert.doesNotMatch(result, /<script|<img|href="javascript:/i);
  assert.match(result, /&lt;script&gt;/);
});

test('renders emphasis, inline code, links and line breaks', () => {
  const result = renderMarkdown('**重点** 与 *强调*，`code`\n下一行\n\n[文档](https://example.com)');
  assert.match(result, /<strong>重点<\/strong>/);
  assert.match(result, /<em>强调<\/em>/);
  assert.match(result, /<code>code<\/code>/);
  assert.match(result, /<br>/);
  assert.match(result, /target="_blank"/);
  assert.match(result, /rel="noopener noreferrer"/);
});

test('renders incomplete streamed fences without interpreting code as HTML', () => {
  const result = renderMarkdown('说明\n\n```html\n<img onerror=alert(1)>');
  assert.match(result, /<pre><code class="language-html">/);
  assert.doesNotMatch(result, /<img/);
});
