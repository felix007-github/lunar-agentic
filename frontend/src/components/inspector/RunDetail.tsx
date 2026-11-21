import { Link } from 'react-router-dom';
import { StepPayload } from './StepPayload';
import { artifactStatusText, executionStatuses, stepStatus } from '../../models/runs.js';
import type { PlatformRun, PlatformStep } from '../../types/runs';

const label = (status: string) => executionStatuses[status as keyof typeof executionStatuses] || status;

export function RunDetail({ run, step }: { run: PlatformRun; step?: PlatformStep }) {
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
