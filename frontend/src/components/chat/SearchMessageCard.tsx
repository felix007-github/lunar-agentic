import { Markdown } from '../markdown/Markdown';
import { SearchAnswer } from './SearchAnswer';
import type { Message } from '../../types/search';
import { UiButton } from '../common/UiButton';
import { getLibrarySourcePath } from '../../models/contract-citation';

type SearchMessageCardProps = {
  message: Message;
  actionsDisabled: boolean;
  onViewFile?: (id: string) => void;
  onSelectMaterial?: (index: number) => void;
};

export function SearchMessageCard({ message, actionsDisabled, onViewFile, onSelectMaterial }: SearchMessageCardProps) {
  const user = message.role === 'user';
  const pending = message.status === 'pending' || message.status === 'streaming';
  const retrieval = message.retrieval;
  const showIndexNotice = message.role === 'assistant' && message.status === 'complete'
    && (retrieval?.fallbackReason === 'vector-index-pending' || retrieval?.fallbackReason === 'vector-index-deferred');
  const showMetadata = showIndexNotice || message.status === 'failed' || message.status === 'interrupted'
    || (pending && Boolean(message.content));
  const sources = message.sources || [];
  const attachment = message.attachmentContext;
  const materialChoice = message.materialClarification;
  const options = (materialChoice ?? message.attachmentClarification)?.options;
  const materialChoices = onSelectMaterial && options?.length ? (
    <div role="group" aria-label={materialChoice ? '选择资料' : '选择 HTML 文件'}>
      <p>{materialChoice ? '选择一份资料，继续回答刚才的问题。' : '选择一份 HTML，继续回答刚才的问题。'}</p>
      <div className="attachment-choice-list">
        {options.map((option, index) => (
          <UiButton plain key={'kind' in option ? `${option.kind}:${option.id}` : option.id} className="chat-file-card" disabled={actionsDisabled} onPress={() => onSelectMaterial(index)}>
            <span className="chat-file-type" aria-hidden="true">{index + 1}</span>
            <strong>{'title' in option ? option.title : option.filename}</strong>
            {'kind' in option && <span className="chat-file-hint">{option.kind === 'library' ? 'Data Bank' : '会话附件'}</span>}
          </UiButton>
        ))}
      </div>
    </div>
  ) : undefined;
  return <article aria-label={user ? '你的消息' : '助手回复'} data-message-request={message.requestId || ''} className={`message ${user ? 'user' : 'assistant'} ${message.status || 'complete'}`}>
    <div className="avatar" aria-hidden="true">{user ? '你' : '↻'}</div>
    <div className="message-main">
      {showMetadata && <div className="message-meta">
        {message.status === 'failed' && <span>回复未完成</span>}
        {message.status === 'interrupted' && <span>执行已中断</span>}
        {pending && message.content && <span className="stream-status">生成中 · 待校验</span>}
        {showIndexNotice && <span>{retrieval?.mode === 'hybrid'
          ? '部分资料的索引尚未就绪，这些资料使用词法检索。'
          : '资料索引尚未就绪，本次使用词法检索。'}</span>}
      </div>}
      <div className="message-content">
        {user && message.citationDocumentId && <UiButton plain className="chat-file-card" onPress={() => onViewFile?.(message.citationDocumentId!)}>
          <span className="chat-file-type" aria-hidden="true">HTML</span><strong>{message.citationFilename}</strong><span className="chat-file-hint">查看文件 →</span>
        </UiButton>}
        {pending && !message.content ? <div className="waiting">{message.stage || '正在回复…'}</div> :
          pending || user ? <Markdown text={message.content} /> : materialChoices || <SearchAnswer message={message} />}
        {attachment && <UiButton plain className="chat-file-card" onPress={() => onViewFile?.(attachment.id)}>
          <span className="chat-file-type" aria-hidden="true">HTML</span><strong>{attachment.filename}</strong><span className="chat-file-hint">查看原文 →</span>
        </UiButton>}
      </div>
      {!user && !pending && message.requestId && <details className="turn-info">
        <summary>{sources.length ? `引用资料 ${sources.length} 条 · ` : ''}查看依据与请求信息</summary>
        {sources.map((source, index) => <article className="source" id={`source-${message.requestId}-${index}`} key={source.id}>
          <strong>{source.title}</strong>
          {source.itemId === undefined
            ? <small>{source.jurisdiction} · {source.year} 年{(source.synthetic ?? source.id.startsWith('DEMO-')) && ' · 合成演示资料'} · [{source.id}]</small>
            : <small>{[source.section, source.match === 'name' ? '名称匹配' : `原文依据 ${index + 1}`].filter(Boolean).join(' · ')}</small>}
          <p>{source.text}</p>
          {source.itemId !== undefined && <a href={getLibrarySourcePath(source, message.requestId)}
            target="_blank" rel="noopener noreferrer">{message.kind === 'library_contract' ? '打开合同原文' : '打开资料'}</a>}
        </article>)}
        <div className="request-info">请求编号：<span data-request-id>{message.requestId}</span></div>
      </details>}
    </div>
  </article>;
}
