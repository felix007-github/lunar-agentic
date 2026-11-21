import { renderMarkdown } from '../../utils/markdown/markdown.mjs';

export function Markdown({ text }: { text?: string }) {
  // The shared renderer disables raw HTML and rejects executable link protocols.
  return <div dangerouslySetInnerHTML={{ __html: renderMarkdown(text || '') }} />;
}
