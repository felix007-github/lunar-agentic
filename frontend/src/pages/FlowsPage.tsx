import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { errorText } from '../services/operations-api';
import { flowsApi } from '../services/flows-api';
import { conversations, conversationGraph } from '../models/conversations.js';
import { FlowNodeDetail } from '../components/inspector/FlowNodeDetail';
import { FlowCanvas } from '../components/inspector/FlowCanvas';
import { UiButton } from '../components/common/UiButton';
import type { BusinessConversation, ConversationItem, FlowGraph, ReviewRecord } from '../types/flows';

export function FlowsPage() {
  const [params, setParams] = useSearchParams();
  const [items, setItems] = useState<ConversationItem[]>([]);
  const [active, setActive] = useState<ConversationItem>();
  const [records, setRecords] = useState<ReviewRecord[]>([]);
  const [selected, setSelected] = useState<string>();
  const [query, setQuery] = useState('');
  const [issuesOnly, setIssuesOnly] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('正在读取采集记录…');
  const viewport = useRef<HTMLDivElement>(null), detail = useRef<HTMLElement>(null);
  const lifetime = useRef<AbortController | undefined>(undefined);
  const busyRef = useRef(false), activeRef = useRef<ConversationItem | undefined>(undefined);
  const recordsRef = useRef<ReviewRecord[]>([]), signature = useRef('');
  const lastIndex = useRef<BusinessConversation[]>([]);
  const loadRef = useRef<((initial?: boolean) => Promise<void>) | undefined>(undefined);
  const graph = useMemo(() => conversationGraph(records) as FlowGraph, [records]);
  const selectedNode = graph.nodes.find(node => node.id === selected) || graph.nodes[0];
  const visible = items.filter(item => (!issuesOnly || item.issueCount) && item.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  function remember(item: ConversationItem) {
    setParams({ conversation: item.id }, { replace: true });
    localStorage.setItem('lunar-flow-conversation', item.id);
  }
  async function choose(item: ConversationItem, config: { requestId?: string } = {}) {
    const changed = activeRef.current?.id !== item.id;
    const nextSignature = JSON.stringify(item.cases.map(record => [record.id, record.revision, record.collection]));
    let nextRecords = recordsRef.current;
    if (changed || signature.current !== nextSignature) {
      nextRecords = await Promise.all(item.cases.map(record => flowsApi.review(record.id, lifetime.current?.signal)));
      recordsRef.current = nextRecords; setRecords(nextRecords); signature.current = nextSignature;
    }
    activeRef.current = item; setActive(item);
    if (changed) setSelected(undefined);
    if (config.requestId) setSelected((conversationGraph(nextRecords) as FlowGraph).nodes.find(node => node.data?.requestId === config.requestId)?.id);
    remember(item);
  }
  async function load(initial = false) {
    const signal = lifetime.current?.signal;
    const [next, queue] = await Promise.all([flowsApi.state(signal), flowsApi.reviews(signal)]);
    if (signal?.aborted) return;
    if (next.business.online) lastIndex.current = next.business.conversations;
    const nextState = { ...next, business: { ...next.business, conversations: next.business.online ? next.business.conversations : lastIndex.current } };
    const nextItems = conversations(nextState, queue.cases) as ConversationItem[];
    setItems(nextItems);
    let desired = nextItems.find(item => item.id === (activeRef.current?.id || params.get('conversation') || localStorage.getItem('lunar-flow-conversation')));
    const requestedRequest = initial ? params.get('request') : null, requestedCase = initial ? params.get('case') : null;
    let notice = '';
    if (requestedRequest) {
      const item = nextItems.find(item => item.requestIds.includes(requestedRequest));
      if (item) desired = item; else notice = '该请求不属于当前业务会话，未加入对话列表。';
    }
    if (requestedCase) {
      const item = nextItems.find(item => item.cases.some(record => record.id === requestedCase));
      if (item) desired = item; else notice = '该历史快照不属于当前法律搜索会话，未加入对话列表。';
    }
    desired ||= nextItems[0];
    if (desired) await choose(desired, { requestId: requestedRequest || undefined });
    else { activeRef.current = undefined; setActive(undefined); recordsRef.current = []; setRecords([]); signature.current = ''; }
    setStatus(notice || (nextState.business.online ? `与法律搜索页同步 ${nextItems.length} 段会话 · 未采集的流程显示待采集` : nextItems.length ? '业务服务离线，显示上次同步的业务会话。' : '业务服务离线，暂时无法同步业务会话列表。'));
  }
  async function action(work: () => Promise<void>) {
    if (busyRef.current) return;
    busyRef.current = true; setLoading(true);
    try { await work(); }
    catch (error) { if (!lifetime.current?.signal.aborted) setStatus(errorText(error)); }
    finally { busyRef.current = false; if (!lifetime.current?.signal.aborted) setLoading(false); }
  }
  loadRef.current = (initial = false) => action(() => load(initial));
  useEffect(() => {
    const controller = new AbortController(); lifetime.current = controller;
    void loadRef.current?.(true);
    const refresh = () => { if (!document.hidden && !detail.current?.contains(document.activeElement)) void loadRef.current?.(); };
    const interval = window.setInterval(refresh, 4000);
    window.addEventListener('focus', refresh);
    return () => { controller.abort(); clearInterval(interval); window.removeEventListener('focus', refresh); };
  }, []);
  function fit() { setZoom(Math.max(.5, Math.min(1, ((viewport.current?.clientWidth || graph.width) - 20) / graph.width))); }
  useLayoutEffect(fit, [active?.id, graph.width]);

  return <div className="flows-page">
    <header><div className="flow-page-heading"><p>PROCESS WORKSPACE</p><Link className="brand" to="/flows">对话流程</Link></div><nav><Link to="/flows?view=runs">任务运行 →</Link><Link id="business-link" to="/search">法律搜索 →</Link><UiButton id="refresh" disabled={loading} onPress={() => void loadRef.current?.()}>刷新采集</UiButton></nav></header>
    <main className="workspace">
      <aside className="conversations"><div className="section-title"><h1>业务对话</h1><span id="conversation-count">{visible.length === items.length ? items.length : `${visible.length}/${items.length}`}</span></div>
        <label className="sr-only" htmlFor="search">搜索对话</label><input id="search" type="search" placeholder="搜索对话…" value={query} onChange={event => setQuery(event.target.value)} />
        <label className="filter"><input type="checkbox" id="issues-only" checked={issuesOnly} onChange={event => setIssuesOnly(event.target.checked)} />只看有问题线索的对话</label>
        <div id="conversations" role="list" aria-label="与法律搜索同步的业务对话">{visible.map(item => <button role="listitem" className={'conversation' + (active?.id === item.id ? ' selected' : '')} data-conversation={item.id} key={item.id} title={item.title} disabled={loading} onClick={() => void action(() => choose(item))}>
          <strong>{item.title}</strong><small>{item.cases.length ? `${item.cases.length} 条已采集记录` : '待采集'}{item.issueCount > 0 && <> · <span className="issue">{item.issueCount} 条问题线索</span></>}</small>
        </button>)}{!visible.length && <p className="empty">{items.length ? '没有匹配的对话。' : '还没有业务对话。先在法律搜索页开始对话。'}</p>}</div>
      </aside>
      <section className="flow-area"><div className="flow-heading"><div><h2 id="conversation-title">{active?.title || '选择一段对话'}</h2><p id="conversation-note">{graph.note || '会话列表与法律搜索页同步。'}</p></div></div>
        <div className="canvas-toolbar"><span>对话执行流程</span>
          <div className="zoom-controls"><UiButton plain id="zoom-out" aria-label="缩小" disabled={loading} onPress={() => setZoom(value => Math.max(.45, value - .1))}>−</UiButton><output id="zoom-value">{Math.round(zoom * 100)}%</output><UiButton plain id="zoom-in" aria-label="放大" disabled={loading} onPress={() => setZoom(value => Math.min(1.6, value + .1))}>＋</UiButton><UiButton plain id="fit" disabled={loading} onPress={() => { fit(); viewport.current?.scrollTo(0, 0); }}>适应画布</UiButton></div>
        </div>
        <p id="status" role="status" aria-live="polite">{status}</p>
        <FlowCanvas graph={graph} zoom={zoom} selectedId={selectedNode?.id} select={setSelected} hasActive={!!active} viewportRef={viewport} />
        <p className="legend"><span className="recorded">已采集</span><span className="success">执行成功</span><span className="error">执行失败</span><span className="unknown">未确认 / 缺失</span><span>步骤执行成功不代表回答正确。</span></p>
      </section>
      <aside id="detail" className="node-detail" ref={detail} aria-label="节点详情"><FlowNodeDetail key={selectedNode?.id} node={selectedNode} graph={graph} select={setSelected} /></aside>
    </main>
  </div>;
}
