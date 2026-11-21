import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { errorText } from '../services/operations-api';
import { flowsApi } from '../services/flows-api';
import { conversations, conversationGraph } from '../models/conversations.js';
import { improvement, improvementStatuses as runStatuses } from '../models/flows.js';
import { FlowNodeDetail } from '../components/inspector/FlowNodeDetail';
import { FlowCanvas } from '../components/inspector/FlowCanvas';
import type { BusinessConversation, ConversationItem, FlowGraph, FlowState, ReviewRecord, ImprovementRun } from '../types/flows';

export function FlowsPage() {
  const [params, setParams] = useSearchParams();
  const [state, setState] = useState<FlowState>();
  const [items, setItems] = useState<ConversationItem[]>([]);
  const [active, setActive] = useState<ConversationItem>();
  const [records, setRecords] = useState<ReviewRecord[]>([]);
  const [mode, setMode] = useState('conversation');
  const [currentRun, setCurrentRun] = useState<ImprovementRun>();
  const [selected, setSelected] = useState<string>();
  const [query, setQuery] = useState('');
  const [issuesOnly, setIssuesOnly] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState('正在读取采集记录…');
  const viewport = useRef<HTMLDivElement>(null), detail = useRef<HTMLElement>(null);
  const lifetime = useRef<AbortController | undefined>(undefined);
  const busyRef = useRef(false), activeRef = useRef<ConversationItem | undefined>(undefined), modeRef = useRef('conversation');
  const recordsRef = useRef<ReviewRecord[]>([]), signature = useRef('');
  const runCache = useRef(new Map<string, ImprovementRun>()), lastIndex = useRef<BusinessConversation[]>([]);
  const loadRef = useRef<((initial?: boolean) => Promise<void>) | undefined>(undefined);
  const graph = useMemo(() => (mode === 'conversation' ? conversationGraph(records) : improvement(currentRun)) as FlowGraph, [records, mode, currentRun]);
  const selectedNode = graph.nodes.find(node => node.id === selected) || graph.nodes[0];
  const visible = items.filter(item => (!issuesOnly || item.issueCount) && item.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const runs = new Map<string, ImprovementRun>();
  const caseIds = new Set(active?.cases.map(record => record.id)), requestIds = new Set(active?.requestIds);
  for (const run of state?.runs || []) if (requestIds.has(run.sourceRequestId!) || caseIds.has(run.sourceReviewId!)) runs.set(run.id, run);
  for (const run of runCache.current.values()) if (requestIds.has(run.source?.requestId || '') || caseIds.has(run.source?.reviewId || '')) runs.set(run.id, run);
  const options = [...runs.values()].sort((a, b) => b.createdAt.localeCompare(a.createdAt));

  function changeMode(value: string) { modeRef.current = value; setMode(value); }
  function remember(item: ConversationItem, nextMode = modeRef.current) {
    const search: Record<string, string> = { conversation: item.id };
    if (nextMode.startsWith('run:')) search.run = nextMode.slice(4);
    setParams(search, { replace: true }); localStorage.setItem('loop-rsi-flow-conversation', item.id);
  }
  async function showRun(id: string, item = activeRef.current) {
    const run = await flowsApi.improvement(id, lifetime.current?.signal);
    runCache.current.set(id, run); setCurrentRun(run); changeMode('run:' + id); setSelected(undefined);
    if (item) remember(item, 'run:' + id);
  }
  async function choose(item: ConversationItem, config: { runId?: string; requestId?: string } = {}) {
    const changed = activeRef.current?.id !== item.id;
    const nextSignature = JSON.stringify(item.cases.map(record => [record.id, record.revision, record.collection]));
    let nextRecords = recordsRef.current;
    if (changed || signature.current !== nextSignature) {
      nextRecords = await Promise.all(item.cases.map(record => flowsApi.review(record.id, lifetime.current?.signal)));
      recordsRef.current = nextRecords; setRecords(nextRecords); signature.current = nextSignature;
    }
    activeRef.current = item; setActive(item);
    if (changed) { setSelected(undefined); changeMode('conversation'); }
    if (config.runId) await showRun(config.runId, item);
    else {
      if (modeRef.current.startsWith('run:')) await showRun(modeRef.current.slice(4), item);
      if (config.requestId) setSelected((conversationGraph(nextRecords) as FlowGraph).nodes.find(node => node.data?.requestId === config.requestId)?.id);
      remember(item);
    }
  }
  async function load(initial = false) {
    const signal = lifetime.current?.signal;
    const [next, queue] = await Promise.all([flowsApi.state(signal), flowsApi.reviews(signal)]);
    if (signal?.aborted) return;
    if (next.business.online) lastIndex.current = next.business.conversations;
    const nextState = { ...next, business: { ...next.business, conversations: next.business.online ? next.business.conversations : lastIndex.current } };
    setState(nextState);
    const nextItems = conversations(nextState, queue.cases) as ConversationItem[];
    setItems(nextItems);
    let desired = nextItems.find(item => item.id === (activeRef.current?.id || params.get('conversation') || localStorage.getItem('loop-rsi-flow-conversation')));
    const requestedRequest = initial ? params.get('request') : null, requestedRun = initial ? params.get('run') : null, requestedCase = initial ? params.get('case') : null;
    let notice = '', runToShow: string | undefined;
    if (requestedRequest) {
      const item = nextItems.find(item => item.requestIds.includes(requestedRequest));
      if (item) desired = item; else notice = '该请求不属于当前业务会话，未加入对话列表。';
    }
    if (requestedCase) {
      const item = nextItems.find(item => item.cases.some(record => record.id === requestedCase));
      if (item) desired = item; else notice = '该历史快照不属于当前法律搜索会话，未加入对话列表。';
    }
    if (requestedRun) {
      const run = await flowsApi.improvement(requestedRun, signal);
      runCache.current.set(run.id, run);
      const item = nextItems.find(item => item.cases.some(record => record.id === run.source?.reviewId) || item.requestIds.includes(run.source?.requestId || ''));
      if (item) { desired = item; runToShow = run.id; } else notice = '该历史改进未关联当前业务会话，未加入对话列表。';
    }
    desired ||= nextItems[0];
    if (desired) await choose(desired, { runId: runToShow, requestId: requestedRequest || undefined });
    else { activeRef.current = undefined; setActive(undefined); recordsRef.current = []; setRecords([]); signature.current = ''; changeMode('conversation'); setCurrentRun(undefined); }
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
  useLayoutEffect(fit, [active?.id, mode, graph.width]);
  async function improve(record: ReviewRecord) {
    const result = await flowsApi.startImprovement(record, lifetime.current?.signal);
    runCache.current.set(result.run.id, result.run); setState(await flowsApi.state(lifetime.current?.signal)); await showRun(result.run.id);
  }

  return <div className="flows-page">
    <header><Link className="brand" to="/flows">↻ Loop <span>对话流程</span></Link><nav><Link to="/evaluations">固定任务评测 →</Link><Link to="/flows?view=runs">任务运行 →</Link><Link id="business-link" to="/search">法律搜索 →</Link><button id="refresh" disabled={loading} onClick={() => void loadRef.current?.()}>刷新采集</button></nav></header>
    <main className="workspace">
      <aside className="conversations"><div className="section-title"><h1>业务对话</h1><span id="conversation-count">{visible.length === items.length ? items.length : `${visible.length}/${items.length}`}</span></div>
        <label className="sr-only" htmlFor="search">搜索对话</label><input id="search" type="search" placeholder="搜索对话…" value={query} onChange={event => setQuery(event.target.value)} />
        <label className="filter"><input type="checkbox" id="issues-only" checked={issuesOnly} onChange={event => setIssuesOnly(event.target.checked)} />只看有问题线索的对话</label>
        <div id="conversations" role="list" aria-label="与法律搜索同步的业务对话">{visible.map(item => <button role="listitem" className={'conversation' + (active?.id === item.id ? ' selected' : '')} data-conversation={item.id} key={item.id} title={item.title} disabled={loading} onClick={() => void action(() => choose(item))}>
          <strong>{item.title}</strong><small>{item.cases.length ? `${item.cases.length} 条已采集记录` : '待采集'}{item.issueCount > 0 && <> · <span className="issue">{item.issueCount} 条问题线索</span></>}</small>
        </button>)}{!visible.length && <p className="empty">{items.length ? '没有匹配的对话。' : '还没有业务对话。先在法律搜索页开始对话。'}</p>}</div>
      </aside>
      <section className="flow-area"><div className="flow-heading"><div><h2 id="conversation-title">{active?.title || '选择一段对话'}</h2><p id="conversation-note">{graph.note || '会话列表与法律搜索页同步。'}</p></div></div>
        <div className="canvas-toolbar"><label className="sr-only" htmlFor="graph-mode">流程记录</label>
          <select id="graph-mode" disabled={loading} value={mode} onChange={event => { const value = event.target.value; void action(async () => { setSelected(undefined); if (value.startsWith('run:')) await showRun(value.slice(4)); else { changeMode('conversation'); setCurrentRun(undefined); if (activeRef.current) remember(activeRef.current, 'conversation'); } }); }}>
            <option value="conversation">对话执行流程</option>{options.map(run => <option key={run.id} value={'run:' + run.id}>改进记录 · {runStatuses[run.status] || run.status} · {new Date(run.createdAt).toLocaleDateString()}</option>)}
          </select>
          <div className="zoom-controls"><button id="zoom-out" aria-label="缩小" disabled={loading} onClick={() => setZoom(value => Math.max(.45, value - .1))}>−</button><output id="zoom-value">{Math.round(zoom * 100)}%</output><button id="zoom-in" aria-label="放大" disabled={loading} onClick={() => setZoom(value => Math.min(1.6, value + .1))}>＋</button><button id="fit" disabled={loading} onClick={() => { fit(); viewport.current?.scrollTo(0, 0); }}>适应画布</button></div>
        </div>
        <p id="status" role="status" aria-live="polite">{status}</p>
        <FlowCanvas graph={graph} zoom={zoom} selectedId={selectedNode?.id} select={setSelected} hasActive={!!active} viewportRef={viewport} />
        <p className="legend"><span className="recorded">已采集</span><span className="success">执行成功</span><span className="error">执行失败</span><span className="unknown">未确认 / 缺失</span><span>步骤执行成功不代表回答正确。</span></p>
      </section>
      <aside id="detail" className="node-detail" ref={detail} aria-label="节点详情"><FlowNodeDetail key={selectedNode?.id} node={selectedNode} graph={graph} records={records} busy={loading} select={setSelected} showRun={id => void action(() => showRun(id))} improve={record => void action(() => improve(record))} /></aside>
    </main>
  </div>;
}
