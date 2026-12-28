import { Button } from "antd";
import { useEffect, useState } from "react";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { risksApi, type RiskAssignee, type RiskItem } from "@/services/risks-api";
import type { RiskAction } from "./risk-status";

interface ExpiryControlsProps {
  item: RiskItem;
  pending?: RiskAction;
  disabled: boolean;
  onAction: (action: RiskAction, assigneeId?: string) => void;
}

export default function ExpiryControls({ item, pending, disabled, onAction }: Readonly<ExpiryControlsProps>) {
  const [assignees, setAssignees] = useState<RiskAssignee[] | null>();
  const [assigneeId, setAssigneeId] = useState(item.assigneeId ?? "");
  const [retry, setRetry] = useState(0);
  const changed = Boolean(assigneeId && assigneeId !== item.assigneeId);

  useEffect(() => {
    if (!item.canAssign) return;
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    void risksApi.assignees(signal).then(response => {
      if (!signal.aborted) setAssignees(response.success ? response.data.items : null);
    }).catch(() => {
      if (!signal.aborted) setAssignees(null);
    });
    return () => controller.abort();
  }, [item.canAssign, retry]);

  return (
    <>
      {item.canAssign && <div className="risk-detail__assignment">
        <label htmlFor="risk-expiry-assignee">{item.assigneeId ? "变更负责人" : "指定负责人"}</label>
        {assignees === null ? <div role="alert">
          负责人列表暂时无法加载。
          <Button size="small" disabled={disabled} onClick={() => {
            setAssignees(undefined);
            setRetry(value => value + 1);
          }}>重试</Button>
        </div> : <div className="risk-detail__assignment-fields">
          <select id="risk-expiry-assignee" aria-label="负责人" value={assigneeId}
            disabled={disabled || !assignees?.length} onChange={event => setAssigneeId(event.target.value)}>
            <option value="" disabled>{assignees ? (assignees.length ? "选择负责人" : "暂无可选负责人") : "正在加载…"}</option>
            {item.assigneeId && !assignees?.some(person => person.id === item.assigneeId) &&
              <option value={item.assigneeId} disabled>{item.assigneeName}</option>}
            {assignees?.map(person => (
              <option value={person.id} key={person.id}>
                {person.displayName && person.displayName !== person.username
                  ? `${person.displayName}（${person.username}）` : person.username}
              </option>
            ))}
          </select>
          <Button htmlType="button" onClick={() => onAction("assign", assigneeId)}
            loading={pending === "assign"} disabled={disabled || !changed}>保存负责人</Button>
        </div>}
        <p>到期前 7 天起，负责人可在 Dashboard 查看提醒。</p>
      </div>}
      {item.canResolve && <div className="risk-detail__actions">
        <Button htmlType="button" onClick={() => onAction("terminated")}
          loading={pending === "terminated"} disabled={disabled || changed}>标记终止</Button>
        <Button htmlType="button" type="primary" onClick={() => onAction("renewed")}
          loading={pending === "renewed"} disabled={disabled || changed}>标记续签</Button>
      </div>}
    </>
  );
}
