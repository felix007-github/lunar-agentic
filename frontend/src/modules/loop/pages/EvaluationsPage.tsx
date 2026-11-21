import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { RSI_API, errorText, request } from '../api';
import type { EvaluationArm, EvaluationCatalog, EvaluationPair, EvaluationRun, EvaluationRunItem, EvaluationVariant } from '../evaluation-types';
import { activeEvaluation, comparisonStatus, createEvaluationStarter, evaluationBudget, evaluationProblem, evaluationStatus, evaluationUrl, recordedNumber, recordedRate, visibleEvaluationPairs } from '../models/evaluation-model.js';
import '../styles/evaluations.css';

const emptyVariant: EvaluationVariant = { modelId: '', prompt: '', strategyId: '' };
const statusText = (status: string) => evaluationStatus[status as keyof typeof evaluationStatus] || status;
const comparisonText = (status: string) => comparisonStatus[status as keyof typeof comparisonStatus] || status;
const show = (value: unknown) => typeof value === 'string' ? value : JSON.stringify(value, null, 2);

function ArmResult({ arm, name }: { arm: EvaluationArm; name: string }) {
  const execution = arm.execution;
  return <section className="evaluation-arm" data-evaluation-arm={name}>
    <h3>{name === 'baseline' ? 'Baseline · 基线' : 'Candidate · 候选'}</h3>
    <p>{statusText(arm.status)} · 程序分数：{recordedNumber(arm.evaluation?.score)}</p>
    {(arm.error || execution?.error) && <p role="alert">{(arm.error || execution?.error)?.code}：{(arm.error || execution?.error)?.message}</p>}
    {execution?.summary ? <div className="evaluation-answer"><h4>{execution.summary.title || '实际摘要'}</h4><p>{execution.summary.overview}</p><ul>{execution.summary.keyPoints.map((point, index) => <li key={index}>{point}</li>)}</ul></div> : <p>尚无成功摘要；不会将缺失结果记作零分。</p>}
    {arm.evaluation && <section><h4>程序检查与证据</h4>{arm.evaluation.checks.map(check => <article key={check.id} className="evaluation-check" data-check-id={check.id} data-check-passed={check.passed}>
      <strong>{check.passed ? '通过' : '未通过'} · {check.label}{check.critical && ' · 关键项'}</strong><pre>{show(check.evidence)}</pre>
    </article>)}</section>}
    {execution && <>
      <p>模型调用：{recordedNumber(execution.metrics.modelCalls)} · 耗时：{recordedNumber(execution.metrics.elapsedMs, ' ms')}<br />Token：{recordedNumber(execution.metrics.totalTokens)} · 费用：未提供</p>
      <details><summary>实际执行证据与调用消息（{execution.attempts.length}）</summary>
        <p className="evaluation-identity">执行 ID：{execution.executionId}<br />输入：{execution.inputHash}<br />执行器：{execution.executorFingerprint}<br />模型：{execution.modelFingerprint}</p>
        {execution.attempts.map(attempt => <section key={attempt.index} className="evaluation-attempt"><h4>#{attempt.index} · {attempt.stage} · {statusText(attempt.status)}</h4><p>{attempt.startedAt} · {recordedNumber(attempt.elapsedMs, ' ms')}</p>
          <h5>实际请求消息</h5><pre>{show(attempt.messages)}</pre><h5>实际输出</h5><pre>{attempt.output?.text ?? '未记录输出'}</pre>
          {attempt.output?.truncated && <p>输出预览已截断；原文 {attempt.output.originalCharacters} 字符，SHA-256：{attempt.output.sha256}</p>}
          <p>输入 Token：{recordedNumber(attempt.usage?.inputTokens)} · 输出 Token：{recordedNumber(attempt.usage?.outputTokens)}</p>
        </section>)}
      </details>
    </>}
  </section>;
}

function RunResults({ run, pair, choosePair }: { run: EvaluationRun; pair?: EvaluationPair; choosePair: (id: string) => void }) {
  const [filter, setFilter] = useState('all');
  const summary = run.summary;
  const rows = visibleEvaluationPairs(run.pairs, filter) as EvaluationPair[];
  return <>
    <section className="evaluation-summary" data-evaluation-conclusion={summary.conclusion}>
      <h2>{comparisonText(summary.conclusion)}</h2><p>{summary.limitation}</p>
      <p>有效配对 {summary.validPairs} / {summary.totalPairs} · 改善 {summary.improved} · 退步 {summary.regressed} · 持平 {summary.tied}<br />失败配对 {summary.failedPairs} · 待完成 {summary.pendingPairs} · 关键项退步 {summary.criticalRegressions}</p>
      <div className="evaluation-table-scroll"><table><caption>仅汇总已记录指标；机械检查不建立语义质量结论</caption><thead><tr><th>指标</th><th>基线</th><th>候选</th></tr></thead><tbody>
        <tr><th>通过率</th><td>{recordedRate(summary.baseline.passRate)}</td><td>{recordedRate(summary.candidate.passRate)}</td></tr>
        <tr><th>平均程序分数</th><td>{recordedNumber(summary.baseline.meanScore)}</td><td>{recordedNumber(summary.candidate.meanScore)}</td></tr>
        <tr><th>平均耗时</th><td>{recordedNumber(summary.baseline.meanElapsedMs, ' ms')}</td><td>{recordedNumber(summary.candidate.meanElapsedMs, ' ms')}</td></tr>
        <tr><th>模型调用 / 总 Token</th><td>{recordedNumber(summary.baseline.modelCalls)} / {recordedNumber(summary.baseline.totalTokens)}</td><td>{recordedNumber(summary.candidate.modelCalls)} / {recordedNumber(summary.candidate.totalTokens)}</td></tr>
        <tr><th>费用</th><td>未提供</td><td>未提供</td></tr>
      </tbody></table></div>
    </section>
    <section><div className="evaluation-section-title"><h2>逐题对比</h2><label>筛选 <select aria-label="逐题筛选" value={filter} onChange={event => setFilter(event.target.value)}><option value="all">全部</option><option value="regressed">退步</option><option value="improved">改善</option><option value="tied">持平</option><option value="failed">执行失败或中断</option><option value="incomplete">结果不完整</option></select></label></div>
      <div className="evaluation-table-scroll"><table><thead><tr><th>固定任务 / 重复</th><th>基线</th><th>候选</th><th>程序分差</th><th>比较</th></tr></thead><tbody>{rows.map(item => <tr key={item.id} data-evaluation-pair={item.id} aria-selected={pair?.id === item.id}>
        <th><button onClick={() => choosePair(item.id)}>{item.title} · #{item.repeat}</button></th><td>{statusText(item.baseline.status)} · {recordedNumber(item.baseline.evaluation?.score)}</td><td>{statusText(item.candidate.status)} · {recordedNumber(item.candidate.evaluation?.score)}</td><td>{recordedNumber(item.comparison.scoreDelta)}</td><td>{comparisonText(item.comparison.status)}</td>
      </tr>)}</tbody></table>{!rows.length && <p>此筛选下没有记录。</p>}</div>
    </section>
    {pair && <section className="evaluation-pair-detail" data-selected-evaluation-pair={pair.id}><h2>{pair.title} · 第 {pair.repeat} 次</h2>
      <p>实际执行顺序：{pair.order.map(value => value === 'baseline' ? '基线' : '候选').join(' → ')} · {comparisonText(pair.comparison.status)}</p>
      {!!pair.comparison.criticalRegressions.length && <p role="alert">关键项退步：{pair.comparison.criticalRegressions.join('、')}</p>}
      <details><summary>固定输入及身份</summary><pre>{show(pair.input)}</pre><p className="evaluation-identity">{pair.inputHash}</p></details>
      <div className="evaluation-arm-grid"><ArmResult arm={pair.baseline} name="baseline" /><ArmResult arm={pair.candidate} name="candidate" /></div>
    </section>}
  </>;
}

export function EvaluationsPage() {
  const [params, setParams] = useSearchParams();
  const selectedId = params.get('experiment') || '';
  const selectedPair = params.get('case') || '';
  const [catalog, setCatalog] = useState<EvaluationCatalog>();
  const [items, setItems] = useState<EvaluationRunItem[]>([]);
  const [run, setRun] = useState<EvaluationRun>();
  const [datasetId, setDatasetId] = useState('');
  const [baseline, setBaseline] = useState<EvaluationVariant>({ ...emptyVariant });
  const [candidate, setCandidate] = useState<EvaluationVariant>({ ...emptyVariant });
  const [repetitions, setRepetitions] = useState(1);
  const [maxCalls, setMaxCalls] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('正在读取固定数据集和历史记录…');
  const [actionMessage, setActionMessage] = useState('');
  const [refreshKey, setRefreshKey] = useState(0);
  const initialized = useRef(false);
  const starter = useRef(createEvaluationStarter((body: unknown) => request<{ run: EvaluationRun }>(RSI_API, '/evaluations/runs', body), () => crypto.randomUUID()));
  const mounted = useRef(true);
  const dataset = catalog?.datasets.find(value => value.id === datasetId);
  const worst = evaluationBudget(dataset, repetitions, baseline, candidate, catalog?.executor.strategies) as number | null;
  const problem = evaluationProblem(catalog, dataset, baseline, candidate, repetitions, maxCalls);
  const running = activeEvaluation(run?.status) || items.some(item => activeEvaluation(item.status));
  const pair = run?.pairs.find(value => value.id === selectedPair) || run?.pairs[0];

  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  useEffect(() => { if (worst !== null) setMaxCalls(worst); }, [worst]);
  useEffect(() => {
    const controller = new AbortController();
    let inFlight = false;
    setRun(previous => previous?.id === selectedId ? previous : undefined);
    async function load() {
      if (inFlight || controller.signal.aborted) return;
      inFlight = true;
      const tasks = await Promise.allSettled([
        request<EvaluationCatalog>(RSI_API, '/evaluations/catalog', undefined, controller.signal),
        request<{ items: EvaluationRunItem[] }>(RSI_API, '/evaluations/runs', undefined, controller.signal),
        selectedId ? request<EvaluationRun>(RSI_API, '/evaluations/runs/' + encodeURIComponent(selectedId), undefined, controller.signal) : Promise.resolve(undefined),
      ]);
      if (!controller.signal.aborted) {
        if (tasks[0].status === 'fulfilled') {
          const next = tasks[0].value; setCatalog(next);
          if (!initialized.current) { initialized.current = true; setDatasetId(next.defaults.datasetId); setBaseline({ ...next.defaults.baseline }); setCandidate({ ...next.defaults.candidate }); setRepetitions(next.defaults.repetitions); }
        }
        if (tasks[1].status === 'fulfilled') setItems(tasks[1].value.items);
        if (tasks[2].status === 'fulfilled' && tasks[2].value) { const next = tasks[2].value; setRun(previous => previous?.id === next.id && previous.revision > next.revision ? previous : next); }
        const errors = tasks.flatMap(task => task.status === 'rejected' ? [errorText(task.reason)] : []);
        setMessage(errors.length ? errors.join(' ') + ' 已读取的记录保留显示。' : '记录已刷新；读取历史和切换任务不调用模型。');
      }
      inFlight = false;
    }
    void load();
    const timer = window.setInterval(() => { if (!document.hidden) void load(); }, 2500);
    return () => { controller.abort(); clearInterval(timer); };
  }, [selectedId, refreshKey]);

  function choose(id: string, pairId?: string) { setParams(evaluationUrl(id, pairId).split('?')[1], { replace: true }); }
  async function start() {
    if (!catalog || !dataset || problem || busy) return;
    const body = { datasetId, datasetHash: dataset.hash, evaluatorFingerprint: catalog.evaluator.fingerprint, executorFingerprint: catalog.executor.fingerprint, baseline, candidate, repetitions, maxCalls };
    setBusy(true); setActionMessage('正在提交评测；请求失败后重试会保留同一请求标识。');
    try {
      const value = await starter.current.start(body) as { run: EvaluationRun };
      if (mounted.current) { setRun(value.run); choose(value.run.id); setActionMessage('评测已保存；完成后可用同一配置显式启动新实验。'); setRefreshKey(value => value + 1); }
    } catch (error) { if (mounted.current) setActionMessage(errorText(error) + ' 请刷新配置后核对；不会自动重新执行。'); }
    finally { if (mounted.current) setBusy(false); }
  }
  async function cancel() {
    if (!run || !activeEvaluation(run.status) || busy) return;
    setBusy(true);
    try { const value = await request<{ run: EvaluationRun }>(RSI_API, '/evaluations/runs/' + encodeURIComponent(run.id) + '/cancel', {}); if (mounted.current) { setRun(value.run); setActionMessage('取消状态已记录，已完成证据保留。'); setRefreshKey(value => value + 1); } }
    catch (error) { if (mounted.current) { setActionMessage(errorText(error) + ' 正在只读刷新最终状态。'); setRefreshKey(value => value + 1); } }
    finally { if (mounted.current) setBusy(false); }
  }
  function variantForm(name: 'baseline' | 'candidate', value: EvaluationVariant, change: (variant: EvaluationVariant) => void) {
    return <fieldset><legend>{name === 'baseline' ? 'Baseline · 基线' : 'Candidate · 候选'}</legend>
      <label>服务端模型<select data-evaluation-model={name} value={value.modelId} onChange={event => change({ ...value, modelId: event.target.value })}><option value="">请选择模型</option>{catalog?.executor.models?.map(model => <option key={model.id} value={model.id} disabled={!model.configured}>{model.label}{!model.configured && '（未配置）'}</option>)}</select></label>
      <label>执行策略<select data-evaluation-strategy={name} value={value.strategyId} onChange={event => change({ ...value, strategyId: event.target.value })}>{catalog?.executor.strategies?.map(strategy => <option key={strategy.id} value={strategy.id}>{strategy.label} · 每题最多 {strategy.maxCalls} 次尝试</option>)}</select></label>
      <label>提示词<textarea data-evaluation-prompt={name} rows={5} maxLength={catalog?.limits.maxPromptChars || 1600} value={value.prompt} onChange={event => change({ ...value, prompt: event.target.value })} /><small>{value.prompt.length} / {catalog?.limits.maxPromptChars || 1600} 字符</small></label>
    </fieldset>;
  }

  return <div className="evaluations-page">
    <header><h1>Loop · 固定任务评测</h1><nav><Link to="/flows?view=runs">任务运行</Link><Link to="/flows">法律对话流程</Link><button data-refresh-evaluations onClick={() => setRefreshKey(value => value + 1)}>刷新记录与配置</button></nav></header>
    <p className="evaluation-notice">只运行固定合成 Studio 摘要；不发布候选，不修改文档或记忆。程序检查通过不等于摘要语义准确或统计显著改善。</p>
    <p role="status" data-evaluation-message>{message}</p>
    {actionMessage && <p role="status" data-evaluation-action-message>{actionMessage}</p>}
    <div className="evaluation-workspace"><aside className="evaluation-history"><h2>评测历史</h2><p>最近 30 次 · 刷新只读</p>{items.map(item => <button key={item.id} data-evaluation-history={item.id} aria-pressed={selectedId === item.id} onClick={() => choose(item.id)}><strong>{item.dataset?.title || item.id}</strong><span>{statusText(item.status)} · {item.summary ? comparisonText(item.summary.conclusion) : item.stage}</span><small>{new Date(item.createdAt).toLocaleString()}</small></button>)}{!items.length && <p>尚无评测记录。</p>}</aside>
      <main className="evaluation-main"><details className="evaluation-draft" open={!selectedId}><summary>配置新评测</summary><div>
        <label>固定数据集<select data-evaluation-dataset value={datasetId} onChange={event => setDatasetId(event.target.value)}>{catalog?.datasets.map(value => <option key={value.id} value={value.id}>{value.title} · {value.version} · {value.cases.length} 题</option>)}</select></label>
        {dataset && <details><summary>查看固定任务与检查规则</summary>{dataset.cases.map(item => <article key={item.id}><h3>{item.title}</h3><pre>{show(item.input)}</pre><pre>{show(item.checks)}</pre></article>)}</details>}
        <div className="evaluation-arm-grid">{variantForm('baseline', baseline, setBaseline)}{variantForm('candidate', candidate, setCandidate)}</div>
        <p>建议一次只修改一个变量，便于判断原因；同时修改模型、提示词或策略时，只比较整个配置组合。</p>
        <div className="evaluation-budget"><label>重复次数<input data-evaluation-repetitions type="number" min={1} max={catalog?.limits.maxRepetitions || 3} value={repetitions} onChange={event => setRepetitions(Number(event.target.value))} /></label><label>调用预算<input data-evaluation-budget type="number" min={worst ?? 1} max={catalog?.limits.maxCalls || 160} value={maxCalls} onChange={event => setMaxCalls(Number(event.target.value))} /></label></div>
        <p data-evaluation-worst>最坏尝试上限：{worst ?? '待配置'} = {dataset?.cases.length ?? '?'} 题 × {repetitions} 次 × 两侧策略上限之和。通常实际调用更少，不能保证；失败尝试也占预算。</p>
        <p>调用参数由服务端固定：传输重试 {catalog?.executor.parameters?.transportRetries ?? '未提供'}；temperature / seed：{recordedNumber(catalog?.executor.parameters?.temperature)} / {recordedNumber(catalog?.executor.parameters?.seed)}。</p>
        <details><summary>数据集、评测器和执行器身份</summary><pre>{show({ datasetHash: dataset?.hash, evaluator: catalog?.evaluator, executorFingerprint: catalog?.executor.fingerprint, models: catalog?.executor.models })}</pre></details>
        {(problem || running) && <p data-evaluation-problem>{problem || '已有评测正在执行，完成或取消后再启动。'}</p>}
        <button className="evaluation-primary" data-start-evaluation disabled={!!problem || running || busy} onClick={() => void start()}>{busy ? '正在提交…' : '开始真实评测'}</button>
      </div></details>
      {run && <article data-evaluation-run={run.id} data-evaluation-status={run.status}><div className="evaluation-section-title"><h2>{run.dataset.title}</h2>{activeEvaluation(run.status) && <button data-cancel-evaluation disabled={busy} onClick={() => void cancel()}>取消执行</button>}</div>
        <p>{statusText(run.status)} · {run.stage} · 修订 {run.revision}</p><p>已知模型调用 {run.budget.knownModelCalls} · 未知调用上限 {run.budget.unknownCallUpperBound} · 预留 {run.budget.reservedCalls} / 总预算 {run.budget.maxCalls}</p>
        {run.error && <p role="alert">{run.error.code}：{run.error.message}</p>}
        <details><summary>本次冻结配置与版本</summary><div className="evaluation-arm-grid">{(['baseline', 'candidate'] as const).map(name => <section key={name}><h3>{name === 'baseline' ? '基线' : '候选'}</h3><p>{run[name].model.label} · {run[name].model.model} · {run[name].strategyId}</p><pre>{run[name].prompt}</pre><p className="evaluation-identity">模型 {run[name].model.fingerprint}<br />提示词 {run[name].promptHash}</p></section>)}</div><pre>{show({ id: run.id, requestId: run.requestId, configFingerprint: run.configFingerprint, dataset: { id: run.dataset.id, version: run.dataset.version, hash: run.dataset.hash }, evaluator: run.evaluator, executor: run.executor, repetitions: run.repetitions })}</pre>
          <button data-copy-evaluation onClick={() => { starter.current.reset(); setActionMessage('已复制为新实验草稿；需要明确点击开始执行。'); setDatasetId(run.dataset.id); setBaseline({ modelId: run.baseline.modelId, prompt: run.baseline.prompt, strategyId: run.baseline.strategyId }); setCandidate({ modelId: run.candidate.modelId, prompt: run.candidate.prompt, strategyId: run.candidate.strategyId }); setRepetitions(run.repetitions); setParams({}, { replace: true }); }}>复制配置为新评测</button>
        </details>
        <RunResults key={run.id} run={run} pair={pair} choosePair={id => choose(run.id, id)} />
      </article>}
      {selectedId && !run && <p>正在读取所选评测；服务离线时保留已经读取的历史。</p>}
      </main>
    </div>
  </div>;
}
