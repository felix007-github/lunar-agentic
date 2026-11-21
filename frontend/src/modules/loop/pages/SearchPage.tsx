import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { LEGAL_API, errorText, request } from '../api';
import { Markdown } from '../Markdown';
import { streamChat } from '../lib/sse.mjs';
import type { ChatState, Conversation, Message } from '../types';

function Answer({ message }: { message: Message }) {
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

function MessageCard({ message, resumeDisabled, onResume }: { message: Message; resumeDisabled: boolean; onResume: (message: Message) => void }) {
  const user = message.role === 'user';
  const pending = message.status === 'pending' || message.status === 'streaming';
  const sources = message.sources || [];
  return <article data-message-request={message.requestId || ''} className={`message ${user ? 'user' : 'assistant'} ${message.status || 'complete'}`}>
    <div className="avatar" aria-hidden="true">{user ? '你' : '↻'}</div>
    <div className="message-main">
      <div className="message-meta"><strong>{user ? '你' : 'Lunar Loop'}</strong>
        {message.status === 'failed' && <span>回复未完成</span>}
        {message.status === 'interrupted' && <span>执行已中断</span>}
        {pending && message.content && <span className="stream-status">生成中 · 待校验</span>}
      </div>
      <div className="message-content">
        {pending && !message.content ? <div className="waiting">{message.stage || '正在回复…'}</div> :
          pending || user ? <Markdown text={message.content} /> : <Answer message={message} />}
      </div>
      {!user && !pending && message.run?.status === 'interrupted' && <section className="run-recovery" data-run-status={message.run.status}>
        <p data-saved-stage={message.run.stage.id}>已保存进度：{message.run.stage.text}</p>
        {message.run.reason && <p className="run-reason">{message.run.reason}</p>}
        {message.run.resumable && <button type="button" data-resume-request={message.requestId} disabled={resumeDisabled} onClick={() => onResume(message)}>继续执行</button>}
      </section>}
      {!user && !pending && message.requestId && <details className="turn-info">
        <summary>{sources.length ? `引用资料 ${sources.length} 条 · ` : ''}查看依据与请求信息</summary>
        {sources.map((source, index) => <article className="source" id={`source-${message.requestId}-${index}`} key={source.id}>
          <strong>{source.title}</strong><small>{source.jurisdiction} · {source.year} 年 · 合成演示资料 · [{source.id}]</small><p>{source.text}</p>
        </article>)}
        <div className="request-info">请求编号：<span data-request-id>{message.requestId}</span><br />
          使用版本：<span data-used-skill>{message.skillId}</span><br />
          <Link data-inspect-request to={'/flows?request=' + encodeURIComponent(message.requestId)}>在 RSI 中查看此请求 →</Link>
        </div>
      </details>}
    </div>
  </article>;
}

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const [state, setState] = useState<ChatState>();
  const [conversation, setConversation] = useState<Conversation>();
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(true);
  const [status, setStatus] = useState('正在加载会话…');
  const [sidebar, setSidebar] = useState(false);
  const busyRef = useRef(true);
  const lifetime = useRef<AbortController | undefined>(undefined);
  const scroll = useRef<HTMLDivElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const follow = useRef(true);
  const api = <T,>(path: string, body?: unknown) => request<T>(LEGAL_API, path, body, lifetime.current?.signal);

  function remember(id: string | null) {
    setCurrentId(id);
    if (id) localStorage.setItem('loop-legal-conversation', id);
    else localStorage.removeItem('loop-legal-conversation');
    setParams(id ? { conversation: id } : {}, { replace: true });
  }
  async function select(id: string) {
    const chat = await api<Conversation>('/conversations/' + encodeURIComponent(id));
    if (lifetime.current?.signal.aborted) return;
    follow.current = true;
    setConversation(chat); remember(chat.id); setSidebar(false);
  }
  useEffect(() => {
    const controller = new AbortController(); lifetime.current = controller;
    void (async () => {
      try {
        const next = await api<ChatState>('/state'); setState(next);
        const task = params.get('task');
        if (task) {
          setInput(next.tasks.find(item => item.id === task)?.question || '');
          remember(null); setStatus('问题已填入，可以修改后发送。');
        } else if (params.get('request')) {
          const chat = await api<Conversation>('/chat/requests/' + encodeURIComponent(params.get('request')!));
          await select(chat.id); setStatus('已载入此请求所在的会话。');
        } else {
          const id = params.get('conversation') || localStorage.getItem('loop-legal-conversation') || next.conversations[0]?.id;
          if (id && next.conversations.some(item => item.id === id)) {
            await select(id); setStatus('继续这段对话，或新建一个问题。');
          } else { remember(null); setStatus('直接输入问题开始对话。'); }
        }
      } catch (error) {
        if (!controller.signal.aborted) setStatus(errorText(error));
      } finally {
        if (!controller.signal.aborted) { busyRef.current = false; setBusy(false); }
      }
    })();
    return () => controller.abort();
  }, []);

  useLayoutEffect(() => {
    if (follow.current && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [conversation]);

  useEffect(() => { if (!busy) textarea.current?.focus(); }, [busy]);

  async function action(work: () => Promise<void>) {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(true);
    try { await work(); }
    catch (error) { if (!lifetime.current?.signal.aborted) setStatus(errorText(error)); }
    finally { if (!lifetime.current?.signal.aborted) { busyRef.current = false; setBusy(false); } }
  }
  function newChat() {
    if (busyRef.current) return;
    setConversation(undefined); remember(null); setInput(''); setSidebar(false);
    setStatus('直接输入问题，开始新的对话。'); textarea.current?.focus();
  }
  async function streamReply(chat: Conversation, requestId: string, endpoint: string, payload: unknown, instruction?: string) {
    const previous = chat.messages.find(message => message.role === 'assistant' && message.requestId === requestId);
    const pending: Message = { id: previous?.id, role: 'assistant', content: '', status: 'pending', requestId };
    const messages = instruction === undefined
      ? chat.messages.map(message => message.role === 'assistant' && message.requestId === requestId ? pending : message)
      : [...chat.messages, { role: 'user', content: instruction, status: 'complete' }, pending];
    follow.current = true;
    setConversation({ ...chat, messages });
    try {
      const result = await streamChat(endpoint, payload, (kind: string, value: { text: string }) => {
        if (lifetime.current?.signal.aborted) return;
        if (kind === 'stage') { setStatus(value.text); pending.stage = value.text; }
        if (kind === 'delta') { pending.content += value.text; pending.status = 'streaming'; }
        setConversation(current => current?.id === chat.id ? { ...current, messages: current.messages.map(message => message.role === 'assistant' && message.requestId === requestId ? { ...pending } : message) } : current);
      }, lifetime.current?.signal) as { conversation: Conversation; result: { kind: string } };
      if (lifetime.current?.signal.aborted) return;
      setConversation(result.conversation);
      setStatus(result.result.kind === 'reply' ? '可以继续补充条件或追问。' : '回答完成，可展开查看本轮引用资料。');
      try { setState(await api<ChatState>('/state')); } catch { /* A list refresh cannot invalidate the saved reply. */ }
    } catch (error) {
      if (lifetime.current?.signal.aborted) return;
      setStatus(errorText(error));
      try {
        setConversation(await api<Conversation>('/conversations/' + encodeURIComponent(chat.id)));
      } catch {
        setConversation(current => current?.id === chat.id ? { ...current, messages: current.messages.map(message => message.role === 'assistant' && message.requestId === requestId ? { ...pending, status: 'failed', content: '未取得本轮回复，请刷新会话查看实际结果。' } : message) } : current);
      }
      // Refreshing after failure is read-only; only the explicit button resumes a run.
      try { setState(await api<ChatState>('/state')); } catch { /* Keep the last known service state. */ }
    } finally { if (!lifetime.current?.signal.aborted) textarea.current?.focus(); }
  }
  async function resume(message: Message) {
    const run = message.run;
    if (busyRef.current || !conversation || !state?.configured || !run?.resumable || run.status !== 'interrupted' ||
      run.conversationId !== conversation.id || message.requestId !== run.requestId) return;
    await action(async () => {
      setStatus('正在继续已保存的执行…');
      await streamReply(conversation, run.requestId, LEGAL_API + '/chat/requests/' + encodeURIComponent(run.requestId) + '/resume', {});
    });
  }
  async function send() {
    const text = input.trim();
    if (busyRef.current || !text || !state?.configured) return;
    await action(async () => {
      const requestId = crypto.randomUUID();
      setStatus('正在理解问题并整理回复…');
      let chat = conversation;
      if (!currentId) { chat = await api<Conversation>('/conversations', {}); remember(chat.id); }
      if (lifetime.current?.signal.aborted || !chat) return;
      setInput('');
      await streamReply(chat, requestId, LEGAL_API + '/chat', { conversationId: chat.id, message: text, requestId }, text);
    });
  }

  return <div className="search-page">
    <aside className={'sidebar' + (sidebar ? ' open' : '')} id="sidebar">
      <Link className="brand" to="/search">↻ Loop <span>法律资料对话</span></Link>
      <button id="new-chat" className="new-chat" disabled={busy} onClick={newChat}>＋ 新建对话</button>
      <p className="sidebar-label">最近对话</p>
      <nav id="conversations" aria-label="会话列表">{state?.conversations.map(chat =>
        <button className={'conversation' + (chat.id === currentId ? ' selected' : '')} data-conversation={chat.id} title={chat.title} key={chat.id} disabled={busy} onClick={() => void action(async () => { await select(chat.id); setStatus('已载入会话，历史回复不会重新生成。'); })}>{chat.title}</button>
      )}</nav>
      <div className="sidebar-footer"><p id="connection">{state ? state.configured ? '● 法律搜索服务已连接' : '需要配置法律搜索服务的模型' : '正在连接法律搜索服务…'}</p><Link id="console-link" to="/flows">RSI 对话流程 →</Link></div>
    </aside>
    <main>
      <header className="chat-header"><div><h1>法律资料搜索</h1><span>对话、检索、总结与引用</span></div><nav>
        <button id="history-toggle" className="mobile-only" aria-label="打开会话列表" onClick={() => setSidebar(!sidebar)}>会话</button>
        <button id="new-chat-mobile" className="mobile-only" disabled={busy} onClick={newChat}>新建</button>
        <button id="refresh" disabled={busy} onClick={() => void action(async () => { setState(await api<ChatState>('/state')); if (currentId) await select(currentId); setStatus('已刷新会话，不会重新调用模型。'); })}>刷新</button>
      </nav></header>
      <div className="chat-scroll" id="chat-scroll" ref={scroll} onScroll={() => { const element = scroll.current!; follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 120; }}>
        <div id="messages">{conversation?.messages.length ? conversation.messages.map((message, index) => <MessageCard key={message.id || `${index}-${message.role}`} message={message} resumeDisabled={busy || !state?.configured} onResume={message => void resume(message)} />) :
          <section className="welcome"><p className="eyebrow">LEGAL SEARCH</p><h2>有什么法律检索问题？</h2><p>直接提问，也可以接着上一轮继续追问。<br />我会结合检索到的资料整理总结，并给出引用。</p>
            <div className="suggestions">{state?.tasks.slice(0, 3).map(task => <button key={task.id} disabled={busy} data-prompt={task.question} onClick={() => { setInput(task.question); textarea.current?.focus(); }}>{task.question}</button>)}</div>
          </section>}
        </div>
      </div>
      <div className="composer-wrap"><p id="status" role="status" aria-live="polite">{status}</p>
        <form id="chat-form" onSubmit={event => { event.preventDefault(); void send(); }}>
          <label className="sr-only" htmlFor="message">输入你的问题</label>
          <textarea id="message" ref={textarea} rows={2} maxLength={6000} placeholder="输入你的法律检索问题，也可以继续追问…" value={input} disabled={busy} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void send(); } }} />
          <div className="composer-bottom"><span>Enter 发送 · Shift + Enter 换行</span><button id="send" className="primary" type="submit" disabled={busy || !state?.configured || !input.trim()}>发送 ↗</button></div>
        </form>
        <p className="composer-note">当前使用合成演示资料库；回答会说明依据与资料限制。</p>
      </div>
    </main>
  </div>;
}
