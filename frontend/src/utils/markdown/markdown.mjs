import MarkdownIt from './vendor/markdown-it.esm.min.mjs';

const markdown = new MarkdownIt({ html: false, breaks: true, linkify: true });
const renderLink = markdown.renderer.rules.link_open || ((tokens, index, options, env, renderer) => renderer.renderToken(tokens, index, options));
markdown.renderer.rules.link_open = (tokens, index, options, env, renderer) => {
  tokens[index].attrSet('target', '_blank');
  tokens[index].attrSet('rel', 'noopener noreferrer');
  return renderLink(tokens, index, options, env, renderer);
};

const renderImage = markdown.renderer.rules.image;
markdown.renderer.rules.image = (tokens, index, options, env, renderer) => {
  tokens[index].attrSet('loading', 'lazy');
  tokens[index].attrSet('referrerpolicy', 'no-referrer');
  return renderImage(tokens, index, options, env, renderer);
};

export function renderMarkdown(text) {
  return `<div class="markdown-body">${markdown.render(String(text ?? ''))}</div>`;
}

export function renderInlineMarkdown(text) {
  return markdown.renderInline(String(text ?? ''));
}
