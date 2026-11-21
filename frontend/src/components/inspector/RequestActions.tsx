import { Link } from 'react-router-dom';
import { useImprovementEligibility } from '../../hooks/useImprovementEligibility';
import { improvementStatuses as runStatuses } from '../../models/flows.js';
import type { ReviewRecord } from '../../types/flows';

export function RequestActions({ record, requestId, busy, showRun, improve }: { record: ReviewRecord; requestId: string; busy: boolean; showRun: (id: string) => void; improve: (record: ReviewRecord) => void }) {
  const { value, error } = useImprovementEligibility(record.id, record.revision);
  return <section className="request-actions">
    <Link to={'/search?request=' + encodeURIComponent(requestId)}>打开这轮原始聊天 →</Link>
    <p className="hint" id="action-status">{error || (value ? value.running ? '已有改进任务执行中，请稍后刷新。' : value.reason : '正在读取关联改进记录…')}</p>
    <div id="related-runs">{value?.runs.map(run => <p key={run.id}><button className="next-node" disabled={busy} data-show-run={run.id} onClick={() => showRun(run.id)}>查看改进流程 · {runStatuses[run.status] || run.status}</button></p>)}</div>
    <button id="improve-request" className="primary" disabled={busy || !value?.eligible || value.running} onClick={() => improve(record)}>基于这轮发起改进</button>
    <p className="hint">查看节点不调用模型；发起改进最多调用模型 9 次。</p>
  </section>;
}
