import type { EvaluationArm } from '../../types/evaluations';
import { evaluationStatusText as statusText, evaluationEvidenceText as show, recordedNumber } from '../../models/evaluations.js';

export function EvaluationArmResult({ arm, name }: { arm: EvaluationArm; name: string }) {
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
