import { renderInlineMarkdown, renderMarkdown } from '../../utils/markdown/markdown.mjs';

export function Markdown({ text, inline }: { text?: string; inline?: boolean }) {
  // The shared renderer disables raw HTML and rejects executable link protocols.
  if (inline) return <span dangerouslySetInnerHTML={{ __html: renderInlineMarkdown(text) }} />;
  return <div dangerouslySetInnerHTML={{ __html: renderMarkdown(text || '') }} />;
}
