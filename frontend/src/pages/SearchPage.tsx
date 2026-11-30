import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { WtIcon } from '@mache-hangar/components/react';
import { errorText } from '../services/operations-api';
import { searchApi } from '../services/search-api';
import { SearchMessageCard } from '../components/chat/SearchMessageCard';
import { SearchCitationMessage } from '../components/chat/SearchCitationMessage';
import { UiButton } from '../components/common/UiButton';
import { citationsApi } from '../services/citations-api';
import { streamChat } from '../services/search-stream.mjs';
import type { ChatState, Conversation, Message } from '../types/search';

export function SearchPage() {
  const [params, setParams] = useSearchParams();
  const [state, setState] = useState<ChatState>();
  const [conversation, setConversation] = useState<Conversation>();
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(true);
  const [status, setStatus] = useState('正在加载会话…');
  const [sidebar, setSidebar] = useState(false);
  const [uploading, setUploading] = useState<string>();
  const [viewing, setViewing] = useState<string>();
  const [historyRead, setHistoryRead] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const viewFile = useCallback((id: string) => setViewing(id), []);
  const busyRef = useRef(true);
  const lifetime = useRef<AbortController | undefined>(undefined);
  const scroll = useRef<HTMLDivElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const follow = useRef(true);

  function remember(id: string | null) {
    setCurrentId(id);
    if (id) localStorage.setItem('loop-legal-conversation', id);
    else localStorage.removeItem('loop-legal-conversation');
    setParams(id ? { conversation: id } : {}, { replace: true });
  }
  async function select(id: string) {
    const chat = await searchApi.conversation(id, lifetime.current?.signal);
    if (lifetime.current?.signal.aborted) return;
    follow.current = true;
    setConversation(chat); remember(chat.id); setSidebar(false); setViewing(undefined); setHistoryRead(value => value + 1);
  }
  useEffect(() => {
    const controller = new AbortController(); lifetime.current = controller;
    void (async () => {
      try {
        const next = await searchApi.state(lifetime.current?.signal); setState(next);
        const task = params.get('task');
        if (task) {
          setInput(next.tasks.find(item => item.id === task)?.question || '');
          remember(null); setStatus('问题已填入，可以修改后发送。');
        } else if (params.get('citation')) {
          const chat = await citationsApi.conversation(params.get('citation')!, controller.signal);
          await select(chat.id);
          setState(await searchApi.state(controller.signal));
          setStatus('已载入文件及其引用标注结果。');
        } else if (params.get('request')) {
          const chat = await searchApi.forRequest(params.get('request')!, lifetime.current?.signal);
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

  useEffect(() => {
    const messages = scroll.current?.querySelector('#messages');
    if (!messages) return;
    const observer = new ResizeObserver(() => {
      if (follow.current && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
    });
    observer.observe(messages);
    return () => observer.disconnect();
  }, []);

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
    setViewing(undefined);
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
      try { setState(await searchApi.state(lifetime.current?.signal)); } catch { /* A list refresh cannot invalidate the saved reply. */ }
    } catch (error) {
      if (lifetime.current?.signal.aborted) return;
      setStatus(errorText(error));
      try {
        setConversation(await searchApi.conversation(chat.id, lifetime.current?.signal));
      } catch {
        setConversation(current => current?.id === chat.id ? { ...current, messages: current.messages.map(message => message.role === 'assistant' && message.requestId === requestId ? { ...pending, status: 'failed', content: '未取得本轮回复，请刷新会话查看实际结果。' } : message) } : current);
      }
      // Refreshing after failure is read-only; only the explicit button resumes a run.
      try { setState(await searchApi.state(lifetime.current?.signal)); } catch { /* Keep the last known service state. */ }
    } finally { if (!lifetime.current?.signal.aborted) textarea.current?.focus(); }
  }
  async function resume(message: Message) {
    const run = message.run;
    if (busyRef.current || !conversation || !state?.configured || !run?.resumable || run.status !== 'interrupted' ||
      run.conversationId !== conversation.id || message.requestId !== run.requestId) return;
    await action(async () => {
      setStatus('正在继续已保存的执行…');
      await streamReply(conversation, run.requestId, searchApi.resumeEndpoint(run.requestId), {});
    });
  }
  async function send() {
    const text = input.trim();
    if (busyRef.current || !text || !state?.configured) return;
    await action(async () => {
      const requestId = crypto.randomUUID();
      setStatus('正在理解问题并整理回复…');
      let chat = conversation;
      if (!currentId) { chat = await searchApi.createConversation(lifetime.current?.signal); remember(chat.id); }
      if (lifetime.current?.signal.aborted || !chat) return;
      setInput('');
      await streamReply(chat, requestId, searchApi.chatEndpoint, { conversationId: chat.id, message: text, requestId }, text);
    });
  }

  async function uploadHtml(file: File) {
    if (!/\.html?$/i.test(file.name)) { setStatus('请选择 .html 或 .htm 文件。'); return; }
    if (file.size > 2 * 1024 * 1024) { setStatus('HTML 文件不能超过 2 MB。'); return; }
    await action(async () => {
      const signal = lifetime.current?.signal;
      const chat = conversation || await searchApi.createConversation(signal);
      remember(chat.id);
      setConversation(chat);
      setStatus('正在上传 HTML…');
      const document = await citationsApi.upload(file, chat.id, input.trim(), signal);
      if (signal?.aborted) return;
      setInput(''); setUploading(document.id); follow.current = true;
      setConversation(await searchApi.conversation(chat.id, signal));
      try { setState(await searchApi.state(signal)); } catch { /* The uploaded file is already saved. */ }
      setStatus('正在生成引用标注，结果会显示在这段对话中…');
      try {
        await citationsApi.analyze(document.id, document.revision, signal);
        if (!signal?.aborted) setStatus('标注已生成，可以查看文件或下载 HTML。');
      } finally {
        if (!signal?.aborted) {
          setUploading(undefined);
          setConversation(await searchApi.conversation(chat.id, signal));
        }
      }
    });
  }

  return <div className="search-page">
    <aside className={'sidebar' + (sidebar ? ' open' : '')} id="sidebar">
      <Link className="brand" to="/search">↻ Loop <span>法律资料对话</span></Link>
      <UiButton plain id="new-chat" className="new-chat" disabled={busy} onPress={newChat}><WtIcon slot="before" name="add" size="16px" aria-hidden="true" />新建对话</UiButton>
      <p className="sidebar-label">最近对话</p>
      <nav id="conversations" aria-label="会话列表">{state?.conversations.map(chat =>
        <Link className={'conversation' + (chat.id === currentId ? ' selected' : '')} to={'/search?conversation=' + encodeURIComponent(chat.id)} aria-current={chat.id === currentId ? 'page' : undefined} aria-disabled={busy} tabIndex={busy ? -1 : undefined} data-conversation={chat.id} title={chat.title} key={chat.id} onClick={event => {
          if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          void action(async () => { await select(chat.id); setStatus('已载入会话，历史回复不会重新生成。'); });
        }}>{chat.title}</Link>
      )}</nav>
      <div className="sidebar-footer"><p id="connection">{state ? state.configured ? '● 法律搜索服务已连接' : '需要配置法律搜索服务的模型' : '正在连接法律搜索服务…'}</p><Link to="/flows">对话流程 →</Link></div>
    </aside>
    <main>
      <header className="chat-header"><div><h1>法律资料搜索</h1><span>对话、检索、总结与引用</span></div><nav>
        <UiButton plain id="history-toggle" className="mobile-only" aria-label="打开会话列表" aria-expanded={sidebar} aria-controls="conversations" onPress={() => setSidebar(!sidebar)}>会话</UiButton>
        <UiButton plain id="new-chat-mobile" className="mobile-only" disabled={busy} onPress={newChat}>新建</UiButton>
        <UiButton plain id="refresh" disabled={busy} onPress={() => void action(async () => { setState(await searchApi.state(lifetime.current?.signal)); if (currentId) await select(currentId); setStatus('已刷新会话，不会重新调用模型。'); })}>刷新</UiButton>
      </nav></header>
      <div className="chat-scroll" id="chat-scroll" ref={scroll} onScroll={() => { const element = scroll.current!; follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 120; }}>
        <div id="messages">{conversation?.messages.length ? conversation.messages.map((message, index) => message.kind === 'citation_task' && message.citationDocumentId
          ? <SearchCitationMessage key={`${message.id}-${historyRead}`} id={message.citationDocumentId} filename={message.citationFilename || 'document.html'} uploading={uploading === message.citationDocumentId} viewing={viewing === message.citationDocumentId} onView={viewFile} onClose={() => setViewing(undefined)} />
          : <SearchMessageCard key={message.id || `${index}-${message.role}`} message={message} resumeDisabled={busy || !state?.configured} onResume={message => void resume(message)} onViewFile={viewFile} />) :
          <section className="welcome"><p className="eyebrow">LEGAL SEARCH</p><h2>有什么法律检索问题？</h2><p>直接提问，也可以上传 HTML 识别并标记引用。<br />文件、候选引用和最终结果都会保留在对话中。</p>
            <div className="suggestions">{state?.tasks.slice(0, 3).map(task => <UiButton plain key={task.id} disabled={busy} data-prompt={task.question} onPress={() => { setInput(task.question); textarea.current?.focus(); }}>{task.question}</UiButton>)}</div>
          </section>}
        </div>
      </div>
      <div className="composer-wrap"><p id="status" role="status" aria-live="polite">{status}</p>
        <form id="chat-form" onSubmit={event => { event.preventDefault(); void send(); }}>
          <label className="sr-only" htmlFor="message">输入你的问题</label>
          <textarea id="message" ref={textarea} rows={2} maxLength={6000} placeholder="输入你的法律检索问题，也可以继续追问…" value={input} disabled={busy} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void send(); } }} />
          <input ref={fileInput} type="file" accept=".html,.htm,text/html" aria-label="选择 HTML 文件" className="citation-file-input" onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void uploadHtml(file); }} />
          <div className="composer-bottom"><div className="composer-tools"><UiButton plain id="upload-html" disabled={busy} onPress={() => fileInput.current?.click()}><WtIcon slot="before" name="upload" size="16px" aria-hidden="true" />上传 HTML</UiButton><span className="composer-hint">Enter 发送 · Shift + Enter 换行</span></div><UiButton id="send" disabled={busy || !state?.configured || !input.trim()} onPress={() => void send()}>发送<WtIcon slot="after" name="msg_send" size="16px" aria-hidden="true" /></UiButton></div>
        </form>
        <p className="composer-note">当前使用合成演示资料库；回答会说明依据与资料限制。</p>
      </div>
    </main>
  </div>;
}
