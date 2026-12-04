import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { WtIcon } from '@mache-hangar/components/react';
import { ConfigProvider } from 'antd';
import { workspaceTheme } from '../assets/styles/workspace-theme';
import { errorText } from '../services/operations-api';
import { searchApi } from '../services/search-api';
import { ComposerToolsMenu } from '../components/assistant/ComposerToolsMenu';
import { SearchMessageCard } from '../components/chat/SearchMessageCard';
import { SearchCitationMessage } from '../components/chat/SearchCitationMessage';
import { ConversationList } from '../components/chat/ConversationList';
import { MessageNavigator } from '../components/chat/MessageNavigator';
import { messageNavigationEntries } from '../models/message-navigation';
import { readConversationPreference, writeBookmarks, writeConversationPreference } from '../models/search-preferences';
import { UiButton } from '../components/common/UiButton';
import { citationsApi } from '../services/citations-api';
import { streamChat } from '../services/search-stream.mjs';
import type { ChatState, Conversation, Message } from '../types/search';

type FilePreview = { id: string; open: boolean };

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
  const [preview, setPreview] = useState<FilePreview>();
  const [previewSlot, setPreviewSlot] = useState<HTMLElement | null>(null);
  const [historyRead, setHistoryRead] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const workspace = useRef<HTMLDivElement>(null);
  const previewTrigger = useRef<HTMLElement | null>(null);
  const previewOpen = preview?.open ?? false;
  const viewFile = useCallback((id: string) => {
    if (document.activeElement instanceof HTMLElement) previewTrigger.current = document.activeElement;
    setPreview({ id, open: true });
  }, []);
  const closePreview = useCallback(() => {
    setPreview(current => current?.open ? { ...current, open: false } : current);
    previewTrigger.current?.focus({ preventScroll: true });
    previewTrigger.current = null;
  }, []);
  const busyRef = useRef(true);
  const lifetime = useRef<AbortController | undefined>(undefined);
  const scroll = useRef<HTMLDivElement>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const follow = useRef(true);
  const navigationEntries = useMemo(() => messageNavigationEntries(conversation?.messages ?? []), [conversation?.messages]);
  const navigationKeys = new Map(navigationEntries.map(entry => [entry.messageIndex, entry.key]));

  useLayoutEffect(() => {
    previewSlot?.toggleAttribute('inert', !previewOpen);
  }, [previewOpen, previewSlot]);

  useEffect(() => {
    if (!preview || preview.open) return;
    const animations = workspace.current?.getAnimations() ?? [];
    let cancelled = false;
    void Promise.allSettled(animations.map(animation => animation.finished)).then(() => {
      if (!cancelled) setPreview(current => current === preview ? undefined : current);
    });
    return () => { cancelled = true; };
  }, [preview]);

  function remember(id: string | null) {
    setCurrentId(id);
    writeConversationPreference(id);
    setParams(id ? { conversation: id } : {}, { replace: true });
  }
  async function select(id: string) {
    const chat = await searchApi.conversation(id, lifetime.current?.signal);
    if (lifetime.current?.signal.aborted) return;
    follow.current = true;
    setConversation(chat); remember(chat.id); setSidebar(false); setPreview(undefined); setHistoryRead(value => value + 1);
    previewTrigger.current = null;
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
          const id = params.get('conversation') || readConversationPreference() || next.conversations[0]?.id;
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
    if (!scroll.current) return;
    if (!conversation?.messages.length) scroll.current.scrollTop = 0;
    else if (follow.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [conversation]);

  useEffect(() => {
    const messages = scroll.current?.querySelector('#messages');
    if (!messages) return;
    const observer = new ResizeObserver(() => {
      if (!scroll.current) return;
      if (!messages.querySelector('.message')) scroll.current.scrollTop = 0;
      else if (follow.current) scroll.current.scrollTop = scroll.current.scrollHeight;
    });
    observer.observe(messages);
    return () => observer.disconnect();
  }, []);

  useEffect(() => { if (!busy) textarea.current?.focus(); }, [busy]);

  async function action(work: () => Promise<void>, propagateError = false) {
    if (busyRef.current) {
      if (propagateError) throw new Error('正在处理对话，请稍后重试。');
      return;
    }
    busyRef.current = true; setBusy(true);
    try { await work(); }
    catch (error) {
      if (!lifetime.current?.signal.aborted) setStatus(errorText(error));
      if (propagateError) throw error;
    }
    finally { if (!lifetime.current?.signal.aborted) { busyRef.current = false; setBusy(false); } }
  }
  function newChat() {
    if (busyRef.current) return;
    setConversation(undefined); remember(null); setInput(''); setSidebar(false);
    setPreview(undefined);
    previewTrigger.current = null;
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
  async function send(choice?: { message: Message; index: number }) {
    const clarificationRequestId = choice?.message.requestId;
    if (choice && (!clarificationRequestId || choice.message !== conversation?.messages.at(-1) ||
      !choice.message.attachmentClarification?.options[choice.index])) return;
    const text = choice ? '第' + (choice.index + 1) + '份' : input.trim();
    if (busyRef.current || !text || !state?.configured) return;
    await action(async () => {
      const requestId = crypto.randomUUID();
      setStatus('正在理解问题并整理回复…');
      let chat = conversation;
      if (!currentId) { chat = await searchApi.createConversation(lifetime.current?.signal); remember(chat.id); }
      if (lifetime.current?.signal.aborted || !chat) return;
      if (!choice) setInput('');
      await streamReply(chat, requestId, searchApi.chatEndpoint, {
        conversationId: chat.id,
        message: text,
        requestId,
        ...(clarificationRequestId ? { clarificationRequestId } : preview?.open ? { attachmentId: preview.id } : {}),
      }, text);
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

  return <ConfigProvider theme={workspaceTheme}><div
    ref={workspace}
    className={previewOpen ? "search-page search-page--with-preview" : "search-page"}
    onKeyDown={event => {
      if (previewOpen && event.key === 'Escape' && !event.defaultPrevented) closePreview();
    }}
  >
    <aside className={'sidebar' + (sidebar ? ' open' : '')} id="sidebar">
      <UiButton plain id="new-chat" className="new-chat" disabled={busy} onPress={newChat}><WtIcon slot="before" name="add" size="16px" aria-hidden="true" />新建对话</UiButton>
      <p className="sidebar-label">最近对话</p>
      <ConversationList
        conversations={state?.conversations ?? []}
        currentId={currentId}
        busy={busy}
        onSelect={id => void action(async () => { await select(id); setStatus('已载入会话，历史回复不会重新生成。'); })}
        onRename={(id, title) => action(async () => {
          const renamed = await searchApi.renameConversation(id, title, lifetime.current?.signal);
          if (lifetime.current?.signal.aborted) return;
          setConversation(current => current?.id === id ? { ...current, title: renamed.title } : current);
          setState(current => current ? { ...current, conversations: current.conversations.map(chat => chat.id === id ? { ...chat, title } : chat) } : current);
          setStatus('对话已重命名。');
        }, true)}
        onDelete={id => action(async () => {
          await searchApi.deleteConversation(id, lifetime.current?.signal);
          if (lifetime.current?.signal.aborted) return;
          writeBookmarks(id, null);
          setState(current => current ? { ...current, conversations: current.conversations.filter(chat => chat.id !== id) } : current);
          if (currentId === id) {
            setConversation(undefined); remember(null); setInput(''); setSidebar(false);
            setPreview(undefined); previewTrigger.current = null;
          }
          setStatus('对话已删除。');
        }, true)}
      />
      <div className="sidebar-footer"><p id="connection">{state ? state.configured ? '服务已连接' : '需要配置助手模型' : '正在连接助手服务…'}</p></div>
    </aside>
    <main aria-label="智能助手">
      <header className="workspace-header search-heading"><p className="search-heading-label">ASSISTANT WORKSPACE</p><span className="search-heading-note">对话 / 资料 / 文档</span></header>
      <div className="chat-body">
      <MessageNavigator key={conversation?.id || 'new'} conversationId={conversation?.id} entries={navigationEntries} scrollRef={scroll} onNavigate={() => { follow.current = false; }} />
      <div className="chat-scroll" id="chat-scroll" ref={scroll} onScroll={() => { const element = scroll.current!; follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 120; }}>
        <div id="messages">{conversation?.messages.length ? conversation.messages.map((message, index) => <div key={message.id || `${index}-${message.role}`} id={'chat-message-' + index} data-message-index={index} data-navigation-key={navigationKeys.get(index)}>{message.kind === 'citation_task' && message.citationDocumentId
          ? <SearchCitationMessage
              key={`${message.id}-${historyRead}`}
              id={message.citationDocumentId}
              filename={message.citationFilename || 'document.html'}
              uploading={uploading === message.citationDocumentId}
              previewSlot={preview?.id === message.citationDocumentId ? previewSlot : null}
              previewOpen={preview?.id === message.citationDocumentId && previewOpen}
              onView={viewFile}
              onClose={closePreview}
            />
          : <SearchMessageCard
              key={message.id || `${index}-${message.role}`}
              message={message}
              actionsDisabled={busy || !state?.configured}
              onResume={message => void resume(message)}
              onViewFile={viewFile}
              onSelectAttachment={index === conversation.messages.length - 1 ? option => void send({ message, index: option }) : undefined}
            />}</div>) :
          <section className="welcome"><div className="welcome-emblem" aria-hidden="true"><WtIcon name="article" size="23px" /></div><p className="eyebrow">A LITTLE CONTEXT. A CLEARER ANSWER.</p><h2>从一个问题，<br />找到有据可循的答案。</h2><p>直接提问，或上传 HTML，让引用清晰可见。<br />文件、引用标注与最终结果，都会留在这段对话里。</p>
            <div className="suggestions">{state?.tasks.slice(0, 3).map((task, index) => <UiButton plain key={task.id} disabled={busy} data-prompt={task.question} onPress={() => { setInput(task.question); textarea.current?.focus(); }}><span className="suggestion-number" aria-hidden="true">0{index + 1}</span><span className="suggestion-question">{task.question}</span><span className="suggestion-arrow" aria-hidden="true">↗</span></UiButton>)}</div>
          </section>}
        </div>
      </div>
      </div>
      <div className="composer-wrap">
        <div className="composer-status">
          <p id="status" role="status" aria-live="polite">{status}</p>
          <nav className="composer-navigation mobile-only" aria-label="会话操作">
            <UiButton plain id="history-toggle" aria-label="打开会话列表" aria-expanded={sidebar} aria-controls="conversations" onPress={() => setSidebar(!sidebar)}>会话</UiButton>
            <UiButton plain id="new-chat-mobile" disabled={busy} onPress={newChat}>新建</UiButton>
          </nav>
        </div>
        <form id="chat-form" onSubmit={event => { event.preventDefault(); void send(); }}>
          <label className="sr-only" htmlFor="message">输入你的问题</label>
          <textarea id="message" ref={textarea} rows={2} maxLength={6000} placeholder="输入你的问题，或围绕资料继续追问…" value={input} disabled={busy} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void send(); } }} />
          <input ref={fileInput} type="file" accept=".html,.htm,text/html" aria-label="选择 HTML 文件" className="citation-file-input" onChange={event => { const file = event.target.files?.[0]; event.target.value = ''; if (file) void uploadHtml(file); }} />
          <div className="composer-bottom">
            <div className="composer-tools">
              <ComposerToolsMenu
                label="添加附件"
                disabled={busy}
                items={[{
                  key: 'upload-html',
                  id: 'upload-html',
                  label: '上传 HTML',
                  icon: <WtIcon name="upload" size="16px" aria-hidden="true" />,
                  onSelect: () => fileInput.current?.click(),
                }]}
              />
              <span className="composer-hint">Enter 发送 · Shift + Enter 换行</span>
            </div>
            <UiButton id="send" disabled={busy || !state?.configured || !input.trim()} onPress={() => void send()}>发送<WtIcon slot="after" name="msg_send" size="16px" aria-hidden="true" /></UiButton>
          </div>
        </form>
        <p className="composer-note">回答会说明引用依据与资料限制。</p>
      </div>
    </main>
    <aside
      ref={setPreviewSlot}
      id="citation-file-panel"
      className="citation-file-panel"
      aria-label="文件预览"
      aria-hidden={!previewOpen}
    />
  </div></ConfigProvider>;
}
