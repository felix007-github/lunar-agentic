import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { RSI_API, errorText, request } from '../api';
import { Markdown } from '../Markdown';
import { conversations, conversationGraph } from '../models/conversation-model.js';
import { improvement } from '../models/flow-model.js';
import type { BusinessConversation, ConversationItem, Eligibility, FlowEdge, FlowGraph, FlowNode, FlowState, ReviewRecord, Run } from '../types';
import { StepPayload } from '../components/StepPayload';
import { RunsPage } from './RunsPage';

const statuses: Record<string, string> = { recorded: '已采集', success: '执行成功', running: '执行中', pending: '待执行 / 未记录', error: '执行失败', failed: '执行失败', skipped: '已跳过', unknown: '未确认', definition: '流程定义' };
const runStatuses: Record<string, string> = { published: '已发布', running: '执行中', queued: '等待开始', publishing: '发布中', rejected: '未通过验证', no_issue: '未复现失败', failed: '执行失败', interrupted: '已中断', publish_unknown: '发布待确认' };
const api = <T,>(path: string, body?: unknown, signal?: AbortSignal) => request<T>(RSI_API, path, body, signal);

function edgeShape(edge: FlowEdge, a: FlowNode, b: FlowNode) {
  if (edge.route === 'round') { const y = b.y - 35; return { path: `M${a.x},${a.y + 66} H18 V${y} H${b.x + 115} V${b.y}`, x: 145, y: y - 10 }; }
  if (edge.route === 'bottom') { const y = 690; return { path: `M${a.x + 115},${a.y + 132} V${a.y + 175} H${a.x - 35} V${y} H${b.x + 115} V${b.y + 132}`, x: (a.x + b.x) / 2 + 115, y: y - 12 }; }
  if (edge.route === 'side') { const x = a.x + 265; return { path: `M${a.x + 115},${a.y + 132} H${x} V${b.y - 25} H${b.x + 115} V${b.y}`, x: x + 12, y: (a.y + b.y) / 2 }; }
  if (a.y === b.y) { const right = b.x > a.x, x1 = a.x + (right ? 230 : 0), x2 = b.x + (right ? 0 : 230); return { path: `M${x1},${a.y + 66} H${x2}`, x: (x1 + x2) / 2, y: a.y + 54 }; }
  const y = (a.y + 132 + b.y) / 2;
  return { path: `M${a.x + 115},${a.y + 132} V${y} H${b.x + 115} V${b.y}`, x: (a.x + b.x) / 2 + 125, y: y - 10 };
}

function RequestActions({ record, requestId, busy, showRun, improve }: { record: ReviewRecord; requestId: string; busy: boolean; showRun: (id: string) => void; improve: (record: ReviewRecord) => void }) {
  const [value, setValue] = useState<Eligibility>();
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    setValue(undefined); setError('');
    void api<Eligibility>('/legal/reviews/' + encodeURIComponent(record.id), undefined, controller.signal).then(setValue).catch(error => { if (!controller.signal.aborted) setError(errorText(error)); });
    return () => controller.abort();
  }, [record.id, record.revision]);
  return <section className="request-actions">
    <Link to={'/search?request=' + encodeURIComponent(requestId)}>打开这轮原始聊天 →</Link>
    <p className="hint" id="action-status">{error || (value ? value.running ? '已有改进任务执行中，请稍后刷新。' : value.reason : '正在读取关联改进记录…')}</p>
    <div id="related-runs">{value?.runs.map(run => <p key={run.id}><button className="next-node" disabled={busy} data-show-run={run.id} onClick={() => showRun(run.id)}>查看改进流程 · {runStatuses[run.status] || run.status}</button></p>)}</div>
    <button id="improve-request" className="primary" disabled={busy || !value?.eligible || value.running} onClick={() => improve(record)}>基于这轮发起改进</button>
    <p className="hint">查看节点不调用模型；发起改进最多调用模型 9 次。</p>
  </section>;
}

function NodeDetail({ node, graph, records, busy, select, showRun, improve }: {
  node?: FlowNode; graph: FlowGraph; records: ReviewRecord[]; busy: boolean;
  select: (id: string) => void; showRun: (id: string) => void; improve: (record: ReviewRecord) => void;
}) {
  if (!node) return <div className="detail-empty"><h2>节点详情</h2><p>点击中间的任意节点查看具体记录。</p></div>;
  const data = node.data || {}, step = data.step || data.步骤;
  const record = records.find(record => record.id === data.caseId);
  const next = graph.edges.filter(edge => edge.from === node.id);
  return <>
    <span className="detail-kind">{statuses[node.status] || node.status}</span><h2>{node.title}</h2>
    {data.execution?.engine === 'langgraph' && <p data-search-executor title={`${data.execution.graph} · ${data.execution.version}`}>搜索执行器：LangGraph</p>}
    {data.message ? <><h3>{data.message.role === 'user' ? '用户消息' : '助手消息'}</h3><div className="message"><Markdown text={data.message.content} /></div></> :
      step ? <StepPayload step={step} /> :
        data.note ? <p>{data.note}</p> : Object.entries(data).filter(([, value]) => value !== undefined).map(([key, value]) => <details key={key}><summary>{key}</summary><pre>{typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</pre></details>)}
    {!!next.length && <><h3>接下来</h3>{next.map((edge, index) => <button className="node-next" data-node={edge.to} key={index} onClick={() => select(edge.to)}>{edge.label || '下一步'} → {graph.nodes.find(node => node.id === edge.to)?.title}</button>)}</>}
    {data.caseId && <details><summary>采集与筛选信息</summary><p>{data.collection?.label || '未记录筛选决定'}</p>{data.collection?.reasons?.map((reason, index) => <p key={index}>{reason}</p>)}<small>采集时间：{data.importedAt ? new Date(data.importedAt).toLocaleString() : '未记录'}<br />请求编号：{data.requestId}</small></details>}
    {record?.source.kind === 'agent_run' && data.requestId && <RequestActions key={record.id} record={record} requestId={data.requestId} busy={busy} showRun={showRun} improve={improve} />}
    <details><summary>完整节点数据</summary><pre>{JSON.stringify(data, null, 2)}</pre></details>
  </>;
}

export function FlowsPage() {
  const [params] = useSearchParams();
  return params.get('view') === 'runs' ? <RunsPage /> : <ConversationFlowsPage />;
}

function ConversationFlowsPage() {
  const [params, setParams] = useSearchParams();
  const [state, setState] = useState<FlowState>();
  const [items, setItems] = useState<ConversationItem[]>([]);
  const [active, setActive] = useState<ConversationItem>();
  const [records, setRecords] = useState<ReviewRecord[]>([]);
  const [mode, setMode] = useState('conversation');
  const [currentRun, setCurrentRun] = useState<Run>();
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
  const runCache = useRef(new Map<string, Run>()), lastIndex = useRef<BusinessConversation[]>([]);
  const loadRef = useRef<((initial?: boolean) => Promise<void>) | undefined>(undefined);
  const graph = useMemo(() => (mode === 'conversation' ? conversationGraph(records) : improvement(currentRun)) as FlowGraph, [records, mode, currentRun]);
  const selectedNode = graph.nodes.find(node => node.id === selected) || graph.nodes[0];
  const visible = items.filter(item => (!issuesOnly || item.issueCount) && item.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));
  const runs = new Map<string, Run>();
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
    const run = await api<Run>('/legal/runs/' + encodeURIComponent(id), undefined, lifetime.current?.signal);
    runCache.current.set(id, run); setCurrentRun(run); changeMode('run:' + id); setSelected(undefined);
    if (item) remember(item, 'run:' + id);
  }
  async function choose(item: ConversationItem, config: { runId?: string; requestId?: string } = {}) {
    const changed = activeRef.current?.id !== item.id;
    const nextSignature = JSON.stringify(item.cases.map(record => [record.id, record.revision, record.collection]));
    let nextRecords = recordsRef.current;
    if (changed || signature.current !== nextSignature) {
      nextRecords = await Promise.all(item.cases.map(record => api<ReviewRecord>('/review/cases/' + encodeURIComponent(record.id), undefined, lifetime.current?.signal)));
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
    const [next, queue] = await Promise.all([api<FlowState>('/legal', undefined, signal), api<{ cases: ReviewRecord[] }>('/review?collection=all', undefined, signal)]);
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
      const run = await api<Run>('/legal/runs/' + encodeURIComponent(requestedRun), undefined, signal);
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
    const result = await api<{ run: Run }>('/legal/runs', { dataScope: 'selected_request', sourceReviewId: record.id, expectedFingerprint: record.fingerprint, expectedReviewRevision: record.revision }, lifetime.current?.signal);
    runCache.current.set(result.run.id, result.run); setState(await api<FlowState>('/legal', undefined, lifetime.current?.signal)); await showRun(result.run.id);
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
        <div className="viewport" id="viewport" ref={viewport} aria-label="对话流程图"><div id="sizer" style={{ width: graph.width * zoom, height: graph.height * zoom }}><div id="canvas" style={{ width: graph.width, height: graph.height, transform: `scale(${zoom})` }}>
          {graph.nodes.length ? <>
            <svg width={graph.width} height={graph.height} aria-hidden="true"><defs><marker id="flow-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10Z" fill="#8296dc" /></marker></defs>
              {graph.edges.map((edge, index) => { const a = graph.nodes.find(node => node.id === edge.from), b = graph.nodes.find(node => node.id === edge.to); if (!a || !b) return null; const shape = edgeShape(edge, a, b); return <g key={index} className={'edge' + (edge.active ? ' active' : '')}><path d={shape.path} markerEnd="url(#flow-arrow)" />{edge.label && <text x={shape.x} y={shape.y} textAnchor="middle">{edge.label}</text>}</g>; })}
            </svg>
            {graph.groups?.map(group => <div className="round-label" key={group.id} style={{ top: group.y }}>{group.title} · {group.description}</div>)}
            {graph.nodes.map(node => <button className={`flow-node ${node.status} ${node.id === selectedNode?.id ? 'selected' : ''}`} data-node={node.id} aria-pressed={node.id === selectedNode?.id} key={node.id} style={{ left: node.x, top: node.y }} onClick={() => setSelected(node.id)}><span className="node-state">{statuses[node.status] || node.status}</span><strong>{node.title}</strong><span className="description">{node.description}</span></button>)}
          </> : <p className="empty">{active ? '这段对话还没有采集到流程，请稍后刷新。' : '暂无业务对话。先在法律搜索页开始对话，再刷新。'}</p>}
        </div></div></div>
        <p className="legend"><span className="recorded">已采集</span><span className="success">执行成功</span><span className="error">执行失败</span><span className="unknown">未确认 / 缺失</span><span>步骤执行成功不代表回答正确。</span></p>
      </section>
      <aside id="detail" className="node-detail" ref={detail} aria-label="节点详情"><NodeDetail key={selectedNode?.id} node={selectedNode} graph={graph} records={records} busy={loading} select={setSelected} showRun={id => void action(() => showRun(id))} improve={record => void action(() => improve(record))} /></aside>
    </main>
  </div>;
}
