import { Markdown } from '../markdown/Markdown';
import { Link } from 'react-router-dom';
import { SearchAnswer } from './SearchAnswer';
import type { Message } from '../../types/search';
import { UiButton } from '../common/UiButton';

export function SearchMessageCard({ message, resumeDisabled, onResume, onViewFile }: { message: Message; resumeDisabled: boolean; onResume: (message: Message) => void; onViewFile?: (id: string) => void }) {
  const user = message.role === 'user';
  const pending = message.status === 'pending' || message.status === 'streaming';
  const sources = message.sources || [];
  return <article data-message-request={message.requestId || ''} className={`message ${user ? 'user' : 'assistant'} ${message.status || 'complete'}`}>
    <div className="avatar" aria-hidden="true">{user ? '你' : '↻'}</div>
    <div className="message-main">
      <div className="message-meta"><strong>{user ? '你' : 'Loop'}</strong>
        {message.status === 'failed' && <span>回复未完成</span>}
        {message.status === 'interrupted' && <span>执行已中断</span>}
        {pending && message.content && <span className="stream-status">生成中 · 待校验</span>}
      </div>
      <div className="message-content">
        {user && message.citationDocumentId && <UiButton plain className="chat-file-card" onPress={() => onViewFile?.(message.citationDocumentId!)}>
          <span className="chat-file-type" aria-hidden="true">HTML</span><strong>{message.citationFilename}</strong><span className="chat-file-hint">查看文件 →</span>
        </UiButton>}
        {pending && !message.content ? <div className="waiting">{message.stage || '正在回复…'}</div> :
          pending || user ? <Markdown text={message.content} /> : <SearchAnswer message={message} />}
      </div>
      {!user && !pending && message.run?.status === 'interrupted' && <section className="run-recovery" data-run-status={message.run.status}>
        <p data-saved-stage={message.run.stage.id}>已保存进度：{message.run.stage.text}</p>
        {message.run.reason && <p className="run-reason">{message.run.reason}</p>}
        {message.run.resumable && <UiButton plain data-resume-request={message.requestId} disabled={resumeDisabled} onPress={() => onResume(message)}>继续执行</UiButton>}
      </section>}
      {!user && !pending && message.requestId && <details className="turn-info">
        <summary>{sources.length ? `引用资料 ${sources.length} 条 · ` : ''}查看依据与请求信息</summary>
        {sources.map((source, index) => <article className="source" id={`source-${message.requestId}-${index}`} key={source.id}>
          <strong>{source.title}</strong><small>{source.jurisdiction} · {source.year} 年 · 合成演示资料 · [{source.id}]</small><p>{source.text}</p>
        </article>)}
        <div className="request-info">请求编号：<span data-request-id>{message.requestId}</span><br />
          使用版本：<span data-used-skill>{message.skillId}</span><br />
          <Link to={'/flows?request=' + encodeURIComponent(message.requestId)}>查看此请求的对话流程 →</Link>
        </div>
      </details>}
    </div>
  </article>;
}
