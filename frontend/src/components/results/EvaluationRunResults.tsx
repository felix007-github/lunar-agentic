import { useState } from 'react';
import type { EvaluationRun, EvaluationPair } from '../../types/evaluations';
import { evaluationStatusText as statusText, evaluationComparisonText as comparisonText, evaluationEvidenceText as show, recordedNumber, recordedRate, visibleEvaluationPairs } from '../../models/evaluations.js';
import { EvaluationArmResult } from './EvaluationArmResult';

export function EvaluationRunResults({ run, pair, choosePair }: { run: EvaluationRun; pair?: EvaluationPair; choosePair: (id: string) => void }) {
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
      <div className="evaluation-arm-grid"><EvaluationArmResult arm={pair.baseline} name="baseline" /><EvaluationArmResult arm={pair.candidate} name="candidate" /></div>
    </section>}
  </>;
}
