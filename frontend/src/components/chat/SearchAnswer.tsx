import { Markdown } from '../markdown/Markdown';
import { getLibrarySourcePath } from '../../models/contract-citation';
import { libraryDocumentTypeNames } from '../../models/library-document-types';
import type { Message } from '../../types/search';

export function SearchAnswer({ message }: { message: Message }) {
  const summary = message.summary;
  const libraryContract = message.kind === 'library_contract';
  const libraryDocument = message.kind === 'library_document';
  const libraryLookup = message.kind === 'library_lookup';
  const libraryAnswer = libraryContract || libraryDocument;
  if (!summary || (!libraryAnswer && !libraryLookup && message.kind !== 'search')) return <Markdown text={message.content} />;
  const sources = message.sources || [];
  const documentCitationIds = libraryDocument && !summary.points.some(point => point.citationIds.length)
    ? sources.filter(source => source.itemId !== undefined).map(source => source.id) : [];
  function showSource(id: string) {
    const source = document.getElementById(id);
    if (!source) return;
    const details = source.closest('details');
    if (details) details.open = true;
    source.scrollIntoView({ block: 'nearest' });
  }
  function renderCitations(ids: string[]) {
    return <span className="citations">{ids.map(id => {
      const sourceIndex = sources.findIndex(source => source.id === id);
      const source = sources[sourceIndex];
      const citationNumber = sourceIndex + 1;
      if (!source) return <span key={id}>[{id}，本轮来源缺失]</span>;
      if (source.itemId !== undefined) return <a key={id} className="library-citation"
        href={getLibrarySourcePath(source, message.requestId)} target="_blank" rel="noopener noreferrer"
        aria-label={`在新标签页查看第 ${citationNumber} 条引用的${libraryContract ? '合同' : ''}原文`}>[{citationNumber}]</a>;
      const target = `source-${message.requestId}-${sourceIndex}`;
      return <a key={id} href={'#' + target}
        onClick={event => { event.preventDefault(); showSource(target); }}>[{libraryAnswer ? citationNumber : id}]</a>;
    })}</span>;
  }
  return <>
    <Markdown text={summary.conclusion} />
    {libraryLookup && sources.length > 0 && <ul>{sources.map(source => source.itemId !== undefined && <li key={source.id}>
      <a className="library-match-link" href={getLibrarySourcePath(source, message.requestId)}
        target="_blank" rel="noopener noreferrer">{source.title}</a>
      <small className="library-match-meta"> · {source.documentType ? libraryDocumentTypeNames[source.documentType] : '未分类'}
        {' · '}{source.match === 'body' ? '正文匹配' : '名称匹配'}</small>
    </li>)}</ul>}
    {!libraryLookup && summary.points.length > 0 && <ul>{summary.points.map((point, index) => <li key={index}>
      <Markdown text={point.text} inline={libraryAnswer} />
      {renderCitations(point.citationIds)}
    </li>)}</ul>}
    {documentCitationIds.length > 0 && <p className="library-answer-citations">原文出处 {renderCitations(documentCitationIds)}</p>}
    {summary.limitations && <p><strong>资料限制：</strong>{summary.limitations}</p>}
  </>;
}
