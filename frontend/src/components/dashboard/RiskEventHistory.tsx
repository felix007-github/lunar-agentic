import { Alert, Button, Drawer, Pagination, Spin } from "antd";
import { useEffect, useState } from "react";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { risksApi, type RiskEvent, type RiskEventPage, type RiskEventScope } from "@/services/risks-api";
import { localDateTime, statusLabels } from "./risk-status";

function describeAction(event: RiskEvent) {
  const assignee = event.assigneeName || "未记录";
  switch (event.action) {
    case "assigned": return `分派给 ${assignee}`;
    case "reassigned": return `改派负责人 · ${event.previousAssigneeName || "未记录"} → ${assignee}`;
    case "unassigned": return `取消分派 · ${event.previousAssigneeName || "未记录"}`;
    case "assignment_snapshot": return `负责人记录 · ${assignee}`;
    case "undone": return event.previousStatus ? `撤销处理（${statusLabels[event.previousStatus]}）` : "撤销处理";
    default: return statusLabels[event.action];
  }
}

function RiskEventList({ scope }: Readonly<{ scope?: RiskEventScope }>) {
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState<RiskEventPage | { error: string }>();

  useEffect(() => {
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    void risksApi.events(page, 10, scope, signal).then(response => {
      if (signal.aborted) return;
      if (!response.success) {
        const error = response.status === 403 ? "当前账号无权查看操作历史。"
          : response.status === 404 || response.status === 409 ? "资料或版本已变化，请刷新 Dashboard。"
          : "操作历史暂时无法加载。";
        setResult({ error });
        return;
      }
      const last = Math.max(1, Math.ceil(response.data.total / response.data.size));
      if (page > last) setPage(last);
      else setResult(response.data);
    }).catch(() => {
      if (!signal.aborted) setResult({ error: "操作历史暂时无法加载。" });
    });
    return () => controller.abort();
  }, [page, retry, scope]);

  if (!result) return <p className="risk-events__feedback" role="status"><Spin size="small" /> 正在加载操作历史…</p>;
  if ("error" in result) return <Alert type="warning" showIcon message={result.error}
    action={<Button size="small" onClick={() => {
      setResult(undefined);
      setRetry(value => value + 1);
    }}>重试</Button>} />;
  if (!result.items.length) return <p className="risk-events__feedback" role="status">暂无操作历史。</p>;

  return <>
    <ol className="risk-events__list">
      {result.items.map(event => (
        <li key={event.id} className="risk-events__row" data-action={event.action}>
          <div className="risk-events__meta">
            <span className="risk-events__actor">{event.actorName || "未记录"}</span>
            <time dateTime={event.occurredAt}>{localDateTime.format(new Date(event.occurredAt))}</time>
          </div>
          {!scope && <strong className="risk-events__title">{event.documentTitle}</strong>}
          <div className="risk-events__action">
            {!scope && <span>{event.kind === "contract_expiry" ? "合同到期" : "验收付款核对"}</span>}
            {!event.currentVersion && <span>历史版本</span>}
            {describeAction(event)}
          </div>
        </li>
      ))}
    </ol>
    {result.total > result.size && <Pagination size="small" current={page} pageSize={result.size}
      total={result.total} showSizeChanger={false} onChange={next => {
        setResult(undefined);
        setPage(next);
      }} />}
  </>;
}

export function RiskItemHistory({ scope }: Readonly<{ scope: RiskEventScope }>) {
  const [open, setOpen] = useState(false);
  return (
    <details className="risk-detail__events" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>本事项操作历史</summary>
      {open && <RiskEventList scope={scope} />}
    </details>
  );
}

export function RiskEventHistory({ open, onClose }: Readonly<{ open: boolean; onClose: () => void }>) {
  return (
    <Drawer className="risk-events" title="操作历史" open={open} onClose={onClose} destroyOnHidden
      width="min(100%, 540px)">
      {open && <RiskEventList />}
    </Drawer>
  );
}
