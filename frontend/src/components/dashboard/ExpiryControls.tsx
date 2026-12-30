import { Button, Popconfirm } from "antd";
import { useEffect, useState } from "react";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { subscribeRiskReminders } from "@/services/risk-reminders";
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
  const [assigneeRequest, setAssigneeRequest] = useState(0);
  const changed = Boolean(assigneeId && assigneeId !== item.assigneeId);

  useEffect(() => subscribeRiskReminders(change => {
    if (change === "access") setAssigneeRequest(value => value + 1);
  }), []);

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
  }, [item.canAssign, assigneeRequest]);

  return (
    <>
      {item.canAssign && <div className="risk-detail__assignment">
        <div className="risk-detail__assignment-header">
          <label htmlFor="risk-expiry-assignee">{item.reassignmentReason ? "改派负责人" : item.assigneeId ? "变更负责人" : "指定负责人"}</label>
          {item.assigneeId && item.assignedAt && <Popconfirm
            title={`确认取消 ${item.assigneeName || "当前负责人"} 的分派吗？`}
            description="该事项将恢复为未指定，相关提醒将消失。"
            placement="topRight" destroyOnHidden
            styles={{ root: { maxWidth: "min(336px, calc(100vw - 24px))", overflowWrap: "anywhere" } }}
            okText="确认取消" cancelText="保留分派"
            disabled={disabled || changed} onConfirm={() => onAction("unassign")}>
            <Button type="link" size="small" htmlType="button" disabled={disabled || changed}
              loading={pending === "unassign"}>取消分派</Button>
          </Popconfirm>}
        </div>
        {assignees === null ? <div role="alert">
          负责人列表暂时无法加载。
          <Button size="small" disabled={disabled} onClick={() => {
            setAssignees(undefined);
            setAssigneeRequest(value => value + 1);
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
