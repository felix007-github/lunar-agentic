import type { EvaluationCatalog, EvaluationVariant } from '../../types/evaluations';

export function EvaluationVariantFields({ name, value, change, catalog }: {
  name: 'baseline' | 'candidate'; value: EvaluationVariant;
  change: (variant: EvaluationVariant) => void; catalog?: EvaluationCatalog;
}) {
  return <fieldset><legend>{name === 'baseline' ? 'Baseline · 基线' : 'Candidate · 候选'}</legend>
    <label>服务端模型<select data-evaluation-model={name} value={value.modelId} onChange={event => change({ ...value, modelId: event.target.value })}><option value="">请选择模型</option>{catalog?.executor.models?.map(model => <option key={model.id} value={model.id} disabled={!model.configured}>{model.label}{!model.configured && '（未配置）'}</option>)}</select></label>
    <label>执行策略<select data-evaluation-strategy={name} value={value.strategyId} onChange={event => change({ ...value, strategyId: event.target.value })}>{catalog?.executor.strategies?.map(strategy => <option key={strategy.id} value={strategy.id}>{strategy.label} · 每题最多 {strategy.maxCalls} 次尝试</option>)}</select></label>
    <label>提示词<textarea data-evaluation-prompt={name} rows={5} maxLength={catalog?.limits.maxPromptChars || 1600} value={value.prompt} onChange={event => change({ ...value, prompt: event.target.value })} /><small>{value.prompt.length} / {catalog?.limits.maxPromptChars || 1600} 字符</small></label>
  </fieldset>;
}
