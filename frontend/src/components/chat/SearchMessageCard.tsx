import { Markdown } from '../markdown/Markdown';
import { SearchAnswer } from './SearchAnswer';
import type { Message } from '../../types/search';
import { UiButton } from '../common/UiButton';

type SearchMessageCardProps = {
  message: Message;
  actionsDisabled: boolean;
  onResume: (message: Message) => void;
  onViewFile?: (id: string) => void;
  onSelectAttachment?: (index: number) => void;
};

export function SearchMessageCard({ message, actionsDisabled, onResume, onViewFile, onSelectAttachment }: SearchMessageCardProps) {
  const user = message.role === 'user';
  const pending = message.status === 'pending' || message.status === 'streaming';
  const showMetadata = message.status === 'failed' || message.status === 'interrupted' || (pending && Boolean(message.content));
  const sources = message.sources || [];
  const attachment = message.attachmentContext;
  const options = message.attachmentClarification?.options;
  const attachmentChoices = onSelectAttachment && options?.length ? (
    <div role="group" aria-label="选择 HTML 文件">
      <p>选择一份 HTML，继续回答刚才的问题。</p>
      <div className="attachment-choice-list">
        {options.map((option, index) => (
          <UiButton plain key={option.id} className="chat-file-card" disabled={actionsDisabled} onPress={() => onSelectAttachment(index)}>
            <span className="chat-file-type" aria-hidden="true">{index + 1}</span>
            <strong>{option.filename}</strong>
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
      </div>}
      <div className="message-content">
        {user && message.citationDocumentId && <UiButton plain className="chat-file-card" onPress={() => onViewFile?.(message.citationDocumentId!)}>
          <span className="chat-file-type" aria-hidden="true">HTML</span><strong>{message.citationFilename}</strong><span className="chat-file-hint">查看文件 →</span>
        </UiButton>}
        {pending && !message.content ? <div className="waiting">{message.stage || '正在回复…'}</div> :
          pending || user ? <Markdown text={message.content} /> : attachmentChoices || <SearchAnswer message={message} />}
        {attachment && <UiButton plain className="chat-file-card" onPress={() => onViewFile?.(attachment.id)}>
          <span className="chat-file-type" aria-hidden="true">HTML</span><strong>{attachment.filename}</strong><span className="chat-file-hint">查看原文 →</span>
        </UiButton>}
      </div>
      {!user && !pending && message.run?.status === 'interrupted' && <section className="run-recovery" data-run-status={message.run.status}>
        <p data-saved-stage={message.run.stage.id}>已保存进度：{message.run.stage.text}</p>
        {message.run.reason && <p className="run-reason">{message.run.reason}</p>}
        {message.run.resumable && <UiButton plain data-resume-request={message.requestId} disabled={actionsDisabled} onPress={() => onResume(message)}>继续执行</UiButton>}
      </section>}
      {!user && !pending && message.requestId && <details className="turn-info">
        <summary>{sources.length ? `引用资料 ${sources.length} 条 · ` : ''}查看依据与请求信息</summary>
        {sources.map((source, index) => <article className="source" id={`source-${message.requestId}-${index}`} key={source.id}>
          <strong>{source.title}</strong><small>{source.jurisdiction} · {source.year} 年{(source.synthetic ?? source.id.startsWith('DEMO-')) && ' · 合成演示资料'} · [{source.id}]</small><p>{source.text}</p>
        </article>)}
        <div className="request-info">请求编号：<span data-request-id>{message.requestId}</span><br />
          使用版本：<span data-used-skill>{message.skillId}</span>
        </div>
      </details>}
    </div>
  </article>;
}
