import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { errorText } from '../services/operations-api';
import { evaluationsApi } from '../services/evaluations-api';
import type { EvaluationCatalog, EvaluationRun, EvaluationRunItem, EvaluationVariant } from '../types/evaluations';
import { activeEvaluation, createEvaluationStarter, evaluationBudget, evaluationProblem, evaluationUrl, recordedNumber, evaluationStatusText as statusText, evaluationComparisonText as comparisonText, evaluationEvidenceText as show } from '../models/evaluations.js';
import { EvaluationRunResults } from '../components/results/EvaluationRunResults';
import { EvaluationVariantFields } from '../components/forms/EvaluationVariantFields';
import '../assets/styles/pages/evaluations.css';

const emptyVariant: EvaluationVariant = { modelId: '', prompt: '', strategyId: '' };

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
  const starter = useRef(createEvaluationStarter(evaluationsApi.start, () => crypto.randomUUID()));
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
        evaluationsApi.catalog(controller.signal),
        evaluationsApi.list(controller.signal),
        selectedId ? evaluationsApi.detail(selectedId, controller.signal) : Promise.resolve(undefined),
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
    try { const value = await evaluationsApi.cancel(run.id); if (mounted.current) { setRun(value.run); setActionMessage('取消状态已记录，已完成证据保留。'); setRefreshKey(value => value + 1); } }
    catch (error) { if (mounted.current) { setActionMessage(errorText(error) + ' 正在只读刷新最终状态。'); setRefreshKey(value => value + 1); } }
    finally { if (mounted.current) setBusy(false); }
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
        <div className="evaluation-arm-grid"><EvaluationVariantFields name="baseline" value={baseline} change={setBaseline} catalog={catalog} /><EvaluationVariantFields name="candidate" value={candidate} change={setCandidate} catalog={catalog} /></div>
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
        <EvaluationRunResults key={run.id} run={run} pair={pair} choosePair={id => choose(run.id, id)} />
      </article>}
      {selectedId && !run && <p>正在读取所选评测；服务离线时保留已经读取的历史。</p>}
      </main>
    </div>
  </div>;
}
