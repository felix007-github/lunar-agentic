import { Markdown } from '../markdown/Markdown';
import { StepPayload } from './StepPayload';
import { RequestActions } from './RequestActions';
import { flowNodeStatuses as statuses } from '../../models/flows.js';
import type { FlowNode, FlowGraph, ReviewRecord } from '../../types/flows';

export function FlowNodeDetail({ node, graph, records, busy, select, showRun, improve }: {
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
