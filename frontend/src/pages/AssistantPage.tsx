import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { WtIcon } from '@mache-hangar/components/react';
import { ConfigProvider } from 'antd';
import { useAuth } from '../auth/useAuth';
import { workspaceTheme } from '../assets/styles/workspace-theme';
import { errorText, LEGAL_API } from '../services/operations-api';
import { searchApi } from '../services/search-api';
import { ComposerToolsMenu } from '../components/assistant/ComposerToolsMenu';
import { SearchMessageCard } from '../components/chat/SearchMessageCard';
import { ConversationAttachmentCard } from '../components/chat/ConversationAttachmentCard';
import { ConversationList } from '../components/chat/ConversationList';
import { MessageNavigator } from '../components/chat/MessageNavigator';
import { messageNavigationEntries } from '../models/message-navigation';
import { readConversationPreference, writeBookmarks, writeConversationPreference } from '../models/search-preferences';
import { UiButton } from '../components/common/UiButton';
import { useAssistantHistorySync } from '../hooks/useAssistantHistorySync';
import { useAssistantLibraryScope } from '../hooks/useAssistantLibraryScope';
import { citationsApi } from '../services/citations-api';
import { committedAssistantMessage, streamChat } from '../services/search-stream.mjs';
import type { AssistantAiStatus, ChatState, Conversation, Message } from '../types/search';

type FilePreview = { id: string; open: boolean };
type ChatCompletion = { conversation: Conversation } | {
  conversationId: string;
  requestId: string;
  assistantMessage?: Message;
  previousConversationRevision?: number;
  conversationRevision?: number;
};
type CreationTiming = { startedAt: number; returnedAt: number };
type AnswerTiming = {
  requestId: string;
  submittedAt: number;
  firstVisibleAt?: number;
  savedReply?: boolean;
  requestAt?: number;
  doneAt?: number;
  creation?: CreationTiming;
};

function browserTime() { return performance.now(); }

function writeCreationTiming(node: HTMLParagraphElement, timing: CreationTiming) {
  const { dataset } = node;
  dataset.answerCreateAwaitMs = String(Math.round(timing.returnedAt - timing.startedAt));
  const url = new URL(LEGAL_API + '/conversations', document.baseURI);
  if (url.origin !== window.location.origin) return;
  const entries = performance.getEntriesByName(url.href, 'resource') as PerformanceResourceTiming[];
  const resource = entries.filter(entry =>
    entry.initiatorType === 'fetch' && entry.fetchStart >= timing.startedAt - 1 &&
    entry.responseEnd <= timing.returnedAt + 1 && entry.requestStart > 0 &&
    entry.fetchStart <= entry.requestStart && entry.requestStart <= entry.responseStart &&
    entry.responseStart <= entry.responseEnd,
  ).at(-1);
  if (!resource) return;
  const { fetchStart, requestStart, responseStart, responseEnd } = resource;
  dataset.answerCreateNetworkQueueMs = String(Math.round(requestStart - fetchStart));
  dataset.answerCreateDnsMs = String(Math.round(resource.domainLookupEnd - resource.domainLookupStart));
  dataset.answerCreateConnectMs = String(Math.round(resource.connectEnd - resource.connectStart));
  dataset.answerCreateTtfbMs = String(Math.round(responseStart - requestStart));
  dataset.answerCreateFetchMs = String(Math.round(responseEnd - fetchStart));
  dataset.answerCreateFetchEpochMs = String(Math.round(performance.timeOrigin + fetchStart));
  dataset.answerCreateRequestEpochMs = String(Math.round(performance.timeOrigin + requestStart));
  dataset.answerCreateResponseEpochMs = String(Math.round(performance.timeOrigin + responseStart));
  dataset.answerCreateEndEpochMs = String(Math.round(performance.timeOrigin + responseEnd));
}

const aiStatusText = {
  checking: '正在探测助手服务…',
  ready: '助手服务已连接',
  unconfigured: '需要配置助手模型',
  unavailable: '助手服务暂不可用',
};

export function AssistantPage() {
  const { user } = useAuth();
  const { search } = useLocation();
  const navigate = useNavigate();
  // Read the opening link once. Selecting a conversation replaces the active URL.
  const [initialParams] = useState(() => new URLSearchParams(search));
  const [state, setState] = useState<ChatState>();
  const [aiStatus, setAiStatus] = useState<AssistantAiStatus | 'checking'>('checking');
  const [conversation, setConversation] = useState<Conversation>();
  const [draftLibraryItemId, setDraftLibraryItemId] = useState(() => initialParams.get('libraryItemId'));
  const [preview, setPreview] = useState<FilePreview>();
  const selectedLibraryId = conversation ? conversation.libraryItemId ?? null : draftLibraryItemId;
  const libraryScope = useAssistantLibraryScope(preview?.open ? null : selectedLibraryId);
  const canSend = aiStatus === 'ready' && (!libraryScope || libraryScope.status === 'ready');
  const [currentId, setCurrentId] = useState<string | null>(null);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(true);
  const [status, setStatus] = useState('正在加载会话…');
  const [sidebar, setSidebar] = useState(false);
  const [previewSlot, setPreviewSlot] = useState<HTMLElement | null>(null);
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
  const publishHistory = useAssistantHistorySync(user?.id, currentId, busy, busyRef, setConversation);
  const lifetime = useRef<AbortController | undefined>(undefined);
  const answerTiming = useRef<AnswerTiming | undefined>(undefined);
  const statusNode = useRef<HTMLParagraphElement>(null);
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

  const remember = useCallback((id: string | null, libraryItemId?: string | null) => {
    setCurrentId(id);
    writeConversationPreference(id);
    const params = new URLSearchParams();
    if (id) params.set('conversation', id);
    if (libraryItemId) params.set('libraryItemId', libraryItemId);
    void navigate({ search: params.size ? `?${params}` : '' }, { replace: true });
  }, [navigate]);
  const showConversation = useCallback((chat: Conversation) => {
    follow.current = true;
    setConversation(chat); remember(chat.id, chat.libraryItemId); setSidebar(false); setPreview(undefined);
    previewTrigger.current = null;
  }, [remember]);
  const select = useCallback(async (id: string) => {
    const signal = lifetime.current?.signal;
    const chat = await searchApi.conversation(id, signal);
    if (!signal?.aborted) showConversation(chat);
  }, [showConversation]);
  const probeAiStatus = useCallback((signal: AbortSignal) => searchApi.aiStatus(signal).then(
    next => { if (!signal.aborted) setAiStatus(next.status); },
    () => { if (!signal.aborted) setAiStatus('unavailable'); },
  ), []);
  useEffect(() => {
    const controller = new AbortController(); lifetime.current = controller;
    void (async () => {
      try {
        const next = await searchApi.state(controller.signal);
        if (controller.signal.aborted) return;
        setState(next);
        const citationId = initialParams.get('citation');
        const requestId = initialParams.get('request');
        const libraryItemId = initialParams.get('libraryItemId') ?? undefined;
        if (citationId) {
          const chat = await citationsApi.conversation(citationId, controller.signal);
          if (controller.signal.aborted) return;
          showConversation(chat);
          setStatus('已载入文件所在的会话。');
          const updated = await searchApi.state(controller.signal);
          if (!controller.signal.aborted) setState(updated);
        } else if (requestId) {
          const chat = await searchApi.forRequest(requestId, controller.signal);
          if (controller.signal.aborted) return;
          showConversation(chat); setStatus('已载入此请求所在的会话。');
        } else {
          const id = initialParams.get('conversation') || (libraryItemId === undefined
            ? readConversationPreference() || next.conversations[0]?.id
            : undefined);
          if (id && next.conversations.some(item => item.id === id)) {
            await select(id);
            if (!controller.signal.aborted) setStatus('继续这段对话，或新建一个问题。');
          } else {
            if (libraryItemId === undefined) remember(null);
            setStatus('');
          }
        }
      } catch (error) {
        if (!controller.signal.aborted) setStatus(errorText(error));
      } finally {
        if (!controller.signal.aborted) { busyRef.current = false; setBusy(false); }
      }
    })();
    void probeAiStatus(controller.signal);
    return () => controller.abort();
  }, [initialParams, probeAiStatus, remember, select, showConversation]);

  useLayoutEffect(() => {
    if (!scroll.current) return;
    if (!conversation?.messages.length) scroll.current.scrollTop = 0;
    else if (follow.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [conversation]);

  useLayoutEffect(() => {
    const timing = answerTiming.current;
    const message = timing && conversation?.messages.find(item =>
      item.role === 'assistant' && item.requestId === timing.requestId,
    );
    if (!timing || !message || (message.status !== 'streaming' && message.status !== 'complete')) return;

    const displayedAt = browserTime();
    const totalMs = Math.round(displayedAt - timing.submittedAt);
    if (timing.firstVisibleAt === undefined && (message.status === 'streaming' ? message.content.trim() : timing.savedReply)) {
      const content = scroll.current?.querySelector(`.assistant[data-message-request="${timing.requestId}"] .message-content`);
      if (content?.textContent?.trim()) timing.firstVisibleAt = displayedAt;
    }
    if (message.status !== 'complete') return;

    answerTiming.current = undefined;
    if (timing.savedReply && timing.firstVisibleAt !== undefined) {
      void searchApi.recordChatMetrics({
        requestId: timing.requestId,
        firstVisibleReplyMs: Math.round(timing.firstVisibleAt - timing.submittedAt),
        totalMs,
      }, lifetime.current?.signal);
    }

    const node = statusNode.current;
    if (!import.meta.env.DEV || !node) return;
    node.dataset.answerDisplayMs = String(totalMs);
    node.dataset.answerStartEpochMs = String(Math.round(performance.timeOrigin + timing.submittedAt));
    node.dataset.answerDisplayEpochMs = String(Math.round(performance.timeOrigin + displayedAt));
    if (timing.creation) writeCreationTiming(node, timing.creation);
    if (timing.requestAt !== undefined) {
      node.dataset.answerRequestMs = String(Math.round(timing.requestAt - timing.submittedAt));
      if (timing.doneAt !== undefined) {
        node.dataset.answerStreamMs = String(Math.round(timing.doneAt - timing.requestAt));
        node.dataset.answerDoneEpochMs = String(Math.round(performance.timeOrigin + timing.doneAt));
      }
      const url = new URL(searchApi.chatEndpoint, document.baseURI).href;
      const resource = performance.getEntriesByName(url, 'resource').at(-1) as PerformanceResourceTiming | undefined;
      if (resource && resource.fetchStart >= timing.requestAt && resource.requestStart >= resource.fetchStart) {
        node.dataset.answerNetworkQueueMs = String(Math.round(resource.requestStart - resource.fetchStart));
      }
    }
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
    setDraftLibraryItemId(null);
    setConversation(undefined); remember(null); setInput(''); setSidebar(false);
    setPreview(undefined);
    previewTrigger.current = null;
    setStatus(''); textarea.current?.focus();
  }
  function removeLibraryScope() {
    if (currentId) {
      void action(async () => {
        const signal = lifetime.current?.signal;
        const chat = await searchApi.clearLibraryScope(currentId, signal);
        if (signal?.aborted) return;
        setConversation(chat);
        remember(chat.id, chat.libraryItemId);
        publishHistory(chat.id);
      });
      return;
    }
    setDraftLibraryItemId(null);
    const params = new URLSearchParams(search);
    params.delete('libraryItemId');
    void navigate({ search: params.size ? `?${params}` : '' }, { replace: true });
    textarea.current?.focus();
  }
  async function streamReply(chat: Conversation, requestId: string, payload: unknown, instruction: string) {
    const signal = lifetime.current?.signal;
    const pending: Message = { id: 'assistant:' + requestId, role: 'assistant', content: '', status: 'pending', requestId };
    const messages = [...chat.messages, { id: 'user:' + requestId, role: 'user', content: instruction, status: 'complete' }, pending];
    let acknowledged = false;
    const applyHistory = (saved: Conversation) => {
      if (saved.id !== chat.id) return false;
      const answer = saved.messages.find(message => message.role === 'assistant' && message.requestId === requestId);
      const timing = answerTiming.current;
      if (timing?.requestId === requestId && answer?.status === 'complete') timing.savedReply = true;
      setConversation(current => current?.id === chat.id ? saved : current);
      if (answer && !acknowledged) publishHistory(saved.id);
      if (answer?.status !== 'complete') return false;
      const { kind, sources } = answer;
      setStatus(kind === 'reply' || ((kind === 'library_contract' || kind === 'library_lookup' || kind === 'library_document' || kind === 'library_qa') && !sources?.length)
        ? '可以继续补充条件或追问。' : '回答完成，可展开查看本轮引用资料。');
      return true;
    };
    follow.current = true;
    setConversation({ ...chat, messages });
    const timing = import.meta.env.DEV ? answerTiming.current : undefined;
    if (timing) answerTiming.current = { ...timing, requestAt: browserTime() };
    try {
      const completion = await streamChat(searchApi.chatEndpoint, payload, (kind: string, value: { text: string }) => {
        if (signal?.aborted) return;
        if (kind === 'stage') { setStatus(value.text); pending.stage = value.text; }
        if (kind === 'delta') { pending.content += value.text; pending.status = 'streaming'; }
        setConversation(current => current?.id === chat.id ? { ...current, messages: current.messages.map(message => message.role === 'assistant' && message.requestId === requestId ? { ...pending } : message) } : current);
      }, signal, timing && (() => {
        const current = answerTiming.current;
        if (current?.requestId === requestId) answerTiming.current = { ...current, doneAt: browserTime() };
      })) as ChatCompletion;
      if (signal?.aborted) return;
      let saved: Conversation;
      if ('conversation' in completion) {
        saved = completion.conversation;
      } else {
        if (completion.conversationId !== chat.id || completion.requestId !== requestId) throw new Error('回复确认与当前请求不匹配。');
        acknowledged = true;
        publishHistory(chat.id);
        const revision = completion.conversationRevision;
        const canApplyInline = typeof chat.revision === 'number'
          && completion.previousConversationRevision === chat.revision
          && typeof revision === 'number'
          && Number.isSafeInteger(revision)
          && revision > chat.revision;
        const answer = canApplyInline ? committedAssistantMessage(completion, requestId) : undefined;
        saved = answer
          ? { ...chat, revision, messages: [...messages.slice(0, -1), answer] }
          : await searchApi.forRequest(requestId, signal);
      }
      if (signal?.aborted) return;
      if (!applyHistory(saved)) throw new Error('无法确认本轮回复，请刷新会话查看。');
    } catch (error) {
      if (signal?.aborted) return;
      const recovered = await searchApi.conversation(chat.id, signal).catch(() => undefined);
      if (signal?.aborted) return;
      if (recovered && applyHistory(recovered)) return;
      const unavailable = acknowledged ? '回复已保存，暂时无法读取，请刷新会话查看。' : '未取得本轮回复，请刷新会话查看实际结果。';
      setStatus(acknowledged ? unavailable : errorText(error));
      if (recovered?.id !== chat.id) {
        setConversation(current => current?.id === chat.id ? {
          ...current,
          revision: undefined,
          messages: current.messages.map(message => message.role === 'assistant' && message.requestId === requestId
            ? { ...pending, status: acknowledged ? 'complete' : 'failed', content: unavailable }
            : message),
        } : current);
      }
    } finally {
      if (!signal?.aborted) {
        try {
          const next = await searchApi.state(signal);
          if (!signal?.aborted) setState(next);
        } catch { /* Keep the last known conversation list. */ }
        if (!signal?.aborted) textarea.current?.focus();
      }
    }
  }
  async function send(choice?: { message: Message; index: number }) {
    const submittedAt = browserTime();
    const clarificationRequestId = choice?.message.requestId;
    const clarification = choice?.message.materialClarification ?? choice?.message.attachmentClarification;
    if (choice && (libraryScope || !clarificationRequestId || choice.message !== conversation?.messages.at(-1) ||
      !clarification?.options[choice.index])) return;
    const text = choice ? '第' + (choice.index + 1) + '份' : input.trim();
    if (busyRef.current || !text || !canSend) return;
    const libraryItemId = libraryScope?.status === 'ready' ? libraryScope.id : undefined;
    await action(async () => {
      const requestId = crypto.randomUUID();
      answerTiming.current = { requestId, submittedAt };
      if (import.meta.env.DEV) {
        const attributes = statusNode.current?.dataset;
        if (attributes) {
          for (const key of Object.keys(attributes)) {
            if (key.startsWith('answer')) delete attributes[key];
          }
        }
      }
      setStatus('正在理解问题并整理回复…');
      const signal = lifetime.current?.signal;
      let chat = conversation;
      if (!currentId) {
        const startedAt = import.meta.env.DEV ? browserTime() : undefined;
        chat = await searchApi.createConversation(signal, libraryItemId);
        if (signal?.aborted) return;
        const timing = answerTiming.current;
        if (startedAt !== undefined && timing?.requestId === requestId) {
          timing.creation = { startedAt, returnedAt: browserTime() };
        }
        remember(chat.id, chat.libraryItemId);
      }
      if (signal?.aborted || !chat) return;
      if (!choice) setInput('');
      if (preview?.open && !clarificationRequestId && chat.libraryItemId) {
        chat = { ...chat, libraryItemId: null };
        remember(chat.id, null);
      }
      await streamReply(chat, requestId, {
        conversationId: chat.id,
        message: text,
        requestId,
        ...(libraryItemId !== undefined ? { libraryItemId } :
          clarificationRequestId ? { clarificationRequestId } : preview?.open ? { attachmentId: preview.id } : {}),
      }, text);
    });
  }

  async function uploadHtml(file: File) {
    if (!/\.html?$/i.test(file.name)) { setStatus('请选择 .html 或 .htm 文件。'); return; }
    if (file.size > 2 * 1024 * 1024) { setStatus('HTML 文件不能超过 2 MB。'); return; }
    await action(async () => {
      const signal = lifetime.current?.signal;
      const selectedId = libraryScope?.status === 'ready' ? libraryScope.id : undefined;
      const chat = conversation || await searchApi.createConversation(signal, selectedId);
      if (signal?.aborted) return;
      remember(chat.id, chat.libraryItemId);
      setConversation(chat);
      setStatus('正在上传 HTML…');
      const attachment = await citationsApi.upload(file, chat.id, signal);
      if (signal?.aborted) return;
      publishHistory(chat.id);
      follow.current = true;
      const updated = await searchApi.conversation(chat.id, signal);
      if (signal?.aborted) return;
      setConversation(updated);
      remember(updated.id, updated.libraryItemId);
      if (chat.libraryItemId || preview?.open) viewFile(attachment.id);
      try { setState(await searchApi.state(signal)); } catch { /* The uploaded file is already saved. */ }
      if (!signal?.aborted) setStatus('HTML 已上传，可以查看文件或围绕原文提问。');
    });
  }

  return <ConfigProvider theme={workspaceTheme}><div
    ref={workspace}
    className={previewOpen ? "assistant-page assistant-page--with-preview" : "assistant-page"}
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
          setConversation(current => current?.id === id ? renamed : current);
          setState(current => current ? { ...current, conversations: current.conversations.map(chat => chat.id === id ? { ...chat, title } : chat) } : current);
          setStatus('对话已重命名。');
        }, true)}
        onDelete={id => action(async () => {
          await searchApi.deleteConversation(id, lifetime.current?.signal);
          if (lifetime.current?.signal.aborted) return;
          writeBookmarks(id, null);
          setState(current => current ? { ...current, conversations: current.conversations.filter(chat => chat.id !== id) } : current);
          if (currentId === id) {
            setDraftLibraryItemId(null);
            setConversation(undefined); remember(null); setInput(''); setSidebar(false);
            setPreview(undefined); previewTrigger.current = null;
          }
          setStatus('对话已删除。');
        }, true)}
      />
      <div className="sidebar-footer">
        <p id="connection" role="status">{aiStatusText[aiStatus]}</p>
        {aiStatus === 'unavailable' && <UiButton plain id="retry-ai-status" onPress={() => {
          const signal = lifetime.current?.signal;
          if (signal) {
            setAiStatus('checking');
            void probeAiStatus(signal);
          }
        }}>重新检测</UiButton>}
      </div>
    </aside>
    <main aria-label="智能助手">
      <header className="workspace-header search-heading"><p className="search-heading-label">ASSISTANT WORKSPACE</p></header>
      <div className="chat-body">
      <MessageNavigator key={conversation?.id || 'new'} conversationId={conversation?.id} entries={navigationEntries} scrollRef={scroll} onNavigate={() => { follow.current = false; }} />
      <div className="chat-scroll" id="chat-scroll" ref={scroll} onScroll={() => { const element = scroll.current!; follow.current = element.scrollHeight - element.scrollTop - element.clientHeight < 120; }}>
        <div id="messages">{conversation?.messages.length ? conversation.messages.map((message, index) => <div key={message.id || `${index}-${message.role}`} id={'chat-message-' + index} data-message-index={index} data-navigation-key={navigationKeys.get(index)}>{message.kind === 'citation_task' && message.citationDocumentId
          ? <ConversationAttachmentCard
              id={message.citationDocumentId}
              filename={message.citationFilename || 'document.html'}
              previewSlot={preview?.id === message.citationDocumentId ? previewSlot : null}
              previewOpen={preview?.id === message.citationDocumentId && previewOpen}
              onView={viewFile}
              onClose={closePreview}
            />
          : <SearchMessageCard
              key={message.id || `${index}-${message.role}`}
              message={message}
              actionsDisabled={busy || !canSend}
              onViewFile={viewFile}
              onSelectMaterial={!libraryScope && index === conversation.messages.length - 1
                ? option => void send({ message, index: option }) : undefined}
            />}</div>) :
          <section className="welcome">
            <div className="welcome-emblem" aria-hidden="true"><WtIcon name="article" size="23px" /></div>
            <h2>文档问答</h2>
            <p>上传 HTML 后，可以基于原文提问、生成摘要或整理条款。</p>
            <div className="welcome-actions">
              <UiButton id="assistant-welcome-upload" type="primary" size="medium" disabled={busy}
                aria-describedby="assistant-welcome-formats" onPress={() => fileInput.current?.click()}>
                <WtIcon slot="before" name="upload" size="16px" aria-hidden="true" />上传 HTML
              </UiButton>
              <span id="assistant-welcome-formats">支持 .html 和 .htm，单文件最大 2 MB。</span>
            </div>
            <p className="welcome-search-scope">可按对方公司查找 Data Bank 中的 HTML 和 PDF 合同，查看条款和原文出处。</p>
          </section>}
        </div>
      </div>
      </div>
      <div className="composer-wrap">
        <div className="composer-status">
          <p id="status" ref={statusNode} role="status" aria-live="polite">{status}</p>
          <nav className="composer-navigation mobile-only" aria-label="会话操作">
            <UiButton plain id="history-toggle" aria-label="打开会话列表" aria-expanded={sidebar} aria-controls="conversations" onPress={() => setSidebar(!sidebar)}>会话</UiButton>
            <UiButton plain id="new-chat-mobile" disabled={busy} onPress={newChat}>新建</UiButton>
          </nav>
        </div>
        <form id="chat-form" onSubmit={event => { event.preventDefault(); void send(); }}>
          {libraryScope && <div className="composer-library-scope" role="group" aria-label="资料范围">
            <WtIcon name="article" size="15px" aria-hidden="true" />
            <span role="status" title={libraryScope.status === 'ready' ? libraryScope.title : undefined}>
              {libraryScope.status === 'ready' ? libraryScope.title :
                libraryScope.status === 'loading' ? '正在读取资料…' : '所选资料不可用'}
            </span>
            <UiButton plain size="min" disabled={busy} aria-label="移除资料范围" onPress={removeLibraryScope}>移除</UiButton>
          </div>}
          <label className="sr-only" htmlFor="message">输入你的问题</label>
          <textarea id="message" ref={textarea} rows={2} maxLength={6000} placeholder={libraryScope ? '围绕所选资料提问…' : '输入问题，或围绕已上传的 HTML 追问…'} value={input} disabled={busy} onChange={event => setInput(event.target.value)} onKeyDown={event => { if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void send(); } }} />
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
            <UiButton id="send" disabled={busy || !canSend || !input.trim()} onPress={() => void send()}>发送<WtIcon slot="after" name="msg_send" size="16px" aria-hidden="true" /></UiButton>
          </div>
        </form>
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
