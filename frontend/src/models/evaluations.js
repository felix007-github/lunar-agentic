export const evaluationStatus = { queued: '等待执行', running: '执行中', completed: '已完成', failed: '执行失败', cancelled: '已取消', interrupted: '执行已中断', pending: '未执行' };
export const comparisonStatus = { improved: '程序指标改善', regressed: '程序指标退步', tied: '程序指标持平', incomplete: '结果不完整', not_started: '尚未形成结果' };
export const activeEvaluation = status => status === 'queued' || status === 'running';
export function evaluationBudget(dataset, repetitions, baseline, candidate, strategies = []) {
  const first = strategies.find(item => item.id === baseline.strategyId);
  const second = strategies.find(item => item.id === candidate.strategyId);
  if (!dataset || !first || !second || !Number.isInteger(repetitions) || repetitions < 1) return null;
  return dataset.cases.length * repetitions * (first.maxCalls + second.maxCalls);
}
export function evaluationProblem(catalog, dataset, baseline, candidate, repetitions, maxCalls) {
  if (!catalog) return '正在读取评测配置。';
  if (catalog.executor.online === false) return catalog.executor.error || '摘要执行服务离线，历史记录仍可查看。';
  if (!dataset) return '请选择固定数据集。';
  if (!Number.isInteger(repetitions) || repetitions < 1 || repetitions > catalog.limits.maxRepetitions) return '重复次数超出限制。';
  for (const variant of [baseline, candidate]) {
    if (!catalog.executor.models?.some(model => model.id === variant.modelId && model.configured)) return '请选择已配置的服务端模型。';
    if (!variant.prompt.trim() || variant.prompt.length > catalog.limits.maxPromptChars) return '提示词不能为空或超过长度限制。';
  }
  const worst = evaluationBudget(dataset, repetitions, baseline, candidate, catalog.executor.strategies);
  if (worst === null) return '请选择受支持的执行策略。';
  if (!Number.isInteger(maxCalls) || maxCalls < worst || maxCalls > catalog.limits.maxCalls) return `调用预算须在 ${worst} 至 ${catalog.limits.maxCalls} 之间。`;
  return '';
}
export function visibleEvaluationPairs(pairs, filter) {
  if (filter === 'failed') return pairs.filter(pair => [pair.baseline.status, pair.candidate.status].some(status => ['failed', 'cancelled', 'interrupted'].includes(status)));
  return filter === 'all' ? pairs : pairs.filter(pair => pair.comparison.status === filter);
}
export const recordedNumber = (value, suffix = '') => typeof value === 'number' && Number.isFinite(value) ? `${Number.isInteger(value) ? value : Number(value.toFixed(3))}${suffix}` : '未提供';
export const recordedRate = value => typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : '未提供';
export const evaluationUrl = (id, pair) => '/evaluations?' + new URLSearchParams({ experiment: id, ...(pair ? { case: pair } : {}) });
export function createEvaluationStarter(send, createId) {
  let pending;
  return {
    reset() { pending = undefined; },
    async start(body) {
      const serialized = JSON.stringify(body);
      if (pending?.serialized !== serialized) pending = { serialized, requestId: createId() };
      const value = await send({ ...body, requestId: pending.requestId });
      pending = undefined;
      return value;
    },
  };
}

export const evaluationStatusText = (status) => evaluationStatus[status] || status;
export const evaluationComparisonText = (status) => comparisonStatus[status] || status;
export const evaluationEvidenceText = (value) => typeof value === 'string' ? value : JSON.stringify(value, null, 2);
