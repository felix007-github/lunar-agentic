import { Markdown } from '../markdown/Markdown';
import type { Message } from '../../types/search';

export function SearchAnswer({ message }: { message: Message }) {
  const summary = message.summary;
  if (!summary || message.kind !== 'search') return <Markdown text={message.content} />;
  const sources = message.sources || [];
  function showSource(id: string) {
    const source = document.getElementById(id);
    if (!source) return;
    const details = source.closest('details');
    if (details) details.open = true;
    source.scrollIntoView({ block: 'nearest' });
  }
  return <>
    <Markdown text={summary.conclusion} />
    <ul>{summary.points.map((point, index) => <li key={index}>
      <Markdown text={point.text} />
      <span className="citations">{point.citationIds.map(id => {
        const sourceIndex = sources.findIndex(source => source.id === id);
        const target = `source-${message.requestId}-${sourceIndex}`;
        return sourceIndex < 0 ? <span key={id}>[{id}，本轮来源缺失]</span> :
          <a key={id} href={'#' + target} onClick={event => { event.preventDefault(); showSource(target); }}>[{id}]</a>;
      })}</span>
    </li>)}</ul>
    <p><strong>资料限制：</strong>{summary.limitations}</p>
  </>;
}
