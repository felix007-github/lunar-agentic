import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { RSI_API, errorText, request } from '../api';
import { StepPayload } from '../components/StepPayload';
import { applicationLabels, artifactStatusText, executionLink, executionStatuses, selectedRun, selectedStep, stepStatus } from '../models/execution-model.js';
import type { PlatformRun, PlatformStep } from '../types';
import '../styles/runs.css';

const api = <T,>(path: string, signal: AbortSignal) => request<T>(RSI_API, path, undefined, signal);
const label = (status: string) => executionStatuses[status as keyof typeof executionStatuses] || status;

function RunDetail({ run, step }: { run: PlatformRun; step?: PlatformStep }) {
  return <>
    <span className="detail-kind">{step ? label(stepStatus(step, run)) : label(run.status)}</span>
    <h2>{step?.name || run.title}</h2>
    <p data-run-executor>执行器：{run.execution.engine} · {run.execution.workflow} · {run.execution.version}</p>
    {run.application === 'studio' && run.subject.type === 'document' && <p><Link data-run-document to={'/human-loop/' + encodeURIComponent(run.subject.id)}>返回 Studio 文档 →</Link></p>}
    {step && <><p>{step.startedAt ? `开始：${new Date(step.startedAt).toLocaleString()}` : '步骤开始时间未记录'}{step.durationMs !== undefined && ` · ${step.durationMs} ms`}</p><StepPayload step={step} /></>}
    {run.error && <p role="alert">{run.error}</p>}
    {!!run.artifacts.length && <section className="run-artifacts"><h3>产物与用户决定</h3>{run.artifacts.map(artifact => <article key={artifact.id} data-artifact-id={artifact.id}>
      <h4>{artifact.kind}</h4><p data-artifact-status={artifact.status}>{artifactStatusText(artifact)}</p>
      <pre>{typeof artifact.preview === 'string' ? artifact.preview : JSON.stringify(artifact.preview, null, 2)}</pre>
      <details><summary>产物元信息</summary><pre>{JSON.stringify(artifact.metadata, null, 2)}</pre></details>
    </article>)}</section>}
    <details><summary>运行与关联信息</summary><pre>{JSON.stringify({ id: run.id, application: run.application, kind: run.kind, subject: run.subject, correlation: run.correlation, revision: run.revision }, null, 2)}</pre></details>
    <details><summary>已记录事件（{run.events.length}）</summary><pre>{JSON.stringify(run.events, null, 2)}</pre></details>
    <p className="run-readonly-note">此页只读取执行记录。人工决定由 Studio 编辑器提交。</p>
  </>;
}

export function RunsPage() {
  const [params, setParams] = useSearchParams();
  const application = params.get('application') || '';
  const task = params.get('task') || '';
  const [items, setItems] = useState<PlatformRun[]>([]);
  const [selection, setSelection] = useState<string>();
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState('正在读取运行记录…');
  const [loading, setLoading] = useState(false);
  const refresh = useRef<(() => void) | undefined>(undefined);
  const run = selectedRun(items, task, application || undefined) as PlatformRun | undefined;
  const step = selectedStep(run, selection) as PlatformStep | undefined;
  const visible = items.filter(item => (!application || item.application === application) && item.title.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()));

  useEffect(() => {
    const controller = new AbortController();
    let inFlight = false;
    const load = async () => {
      if (inFlight || controller.signal.aborted) return;
      inFlight = true; setLoading(true);
      try {
        const filter = application ? '?application=' + encodeURIComponent(application) : '';
        const value = await api<{ items: PlatformRun[] }>('/runs' + filter, controller.signal);
        let next = value.items;
        if (task && application && !next.some(item => item.id === task && item.application === application)) {
          const detail = await api<PlatformRun>('/runs/' + encodeURIComponent(task) + filter, controller.signal);
          next = [detail, ...next];
        }
        if (!controller.signal.aborted) {
          setItems(next);
          setStatus(`已采集 ${next.length} 条运行记录 · 刷新只读取记录，不调用模型`);
        }
      } catch (error) {
        if (!controller.signal.aborted) setStatus(errorText(error) + ' 已读取的记录保留显示。');
      } finally {
        inFlight = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    refresh.current = () => { void load(); };
    void load();
    const poll = window.setInterval(() => { if (!document.hidden) void load(); }, 4000);
    return () => { controller.abort(); clearInterval(poll); refresh.current = undefined; };
  }, [application, task]);

  function choose(item: PlatformRun) {
    setSelection(undefined);
    setParams(executionLink(item).split('?')[1], { replace: true });
  }

  return <div className="flows-page execution-runs-page">
    <header><Link className="brand" to="/flows?view=runs">↻ Loop <span>任务运行</span></Link><nav><Link to="/evaluations">固定任务评测 →</Link><Link to="/flows">法律对话流程 →</Link><button data-refresh-runs disabled={loading} onClick={() => refresh.current?.()}>刷新记录</button></nav></header>
    <main className="runs-workspace">
      <aside className="run-index"><h1>任务运行</h1>
        <label htmlFor="run-application">应用</label><select id="run-application" value={application} onChange={event => { setItems([]); setSelection(undefined); setParams(event.target.value ? { view: 'runs', application: event.target.value } : { view: 'runs' }, { replace: true }); }}><option value="">全部应用</option><option value="studio">Studio 文档任务</option><option value="legal-search">法律搜索</option></select>
        <label className="sr-only" htmlFor="run-search">搜索任务</label><input id="run-search" type="search" placeholder="搜索任务…" value={query} onChange={event => setQuery(event.target.value)} />
        <div className="run-list" aria-label="运行任务列表">{visible.map(item => <button data-run-id={item.id} data-run-application={item.application} aria-pressed={run?.id === item.id && run.application === item.application} key={item.application + ':' + item.id} onClick={() => choose(item)}>
          <strong>{item.title}</strong><span>{applicationLabels[item.application]} · {label(item.status)}</span><small>{new Date(item.updatedAt).toLocaleString()}</small>
        </button>)}{!visible.length && <p className="empty">{items.length ? '没有匹配的任务。' : '尚无已采集的运行记录。'}</p>}</div>
      </aside>
      <section className="run-execution"><h2>{run?.title || '选择一条运行记录'}</h2><p role="status" aria-live="polite">{status}</p>
        {run && <><p data-run-status={run.status}>{label(run.status)} · {applicationLabels[run.application]}</p><p className="run-readonly-note">步骤按保存顺序展示；不根据记录顺序推断并行任务之间的依赖。</p>
          <ol className="run-steps" aria-label="已记录的实际步骤">{run.steps.map(item => <li key={item.id}><button data-step-id={item.id} aria-pressed={step?.id === item.id} onClick={() => setSelection(item.id)}>
            <span>{label(stepStatus(item, run))}</span><strong>{item.name}</strong><small>{item.durationMs === undefined ? '耗时未记录' : `${item.durationMs} ms`}</small>
          </button></li>)}</ol>{!run.steps.length && <p className="empty">此运行尚未记录执行步骤。</p>}</>}
      </section>
      <aside className="node-detail run-detail" aria-label="运行节点详情">{run ? <RunDetail run={run} step={step} /> : <p>选择任务和步骤查看输入、输出与人工确认记录。</p>}</aside>
    </main>
  </div>;
}
