import {
  BellOutlined,
  CalendarOutlined,
  ClockCircleOutlined,
  ExportOutlined,
  FileSearchOutlined,
  HistoryOutlined,
  RightOutlined,
  SyncOutlined,
  UserSwitchOutlined,
} from "@ant-design/icons";
import { Alert, Button, ConfigProvider, Drawer, Pagination, Spin } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { workspaceSurfaceTheme } from "@/assets/styles/workspace-theme";
import DashboardSideRail from "@/components/dashboard/DashboardSideRail";
import ExpiryControls from "@/components/dashboard/ExpiryControls";
import { RiskEventHistory, RiskItemHistory } from "@/components/dashboard/RiskEventHistory";
import { localDateTime, statusLabels, type RiskAction } from "@/components/dashboard/risk-status";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { notifyRiskReminders, subscribeRiskReminders } from "@/services/risk-reminders";
import { risksApi, type ProcessedRisk, type RiskDashboard, type RiskItem, type RiskResolutionStatus, type RiskUrgency } from "@/services/risks-api";
import "@/assets/styles/pages/risk-dashboard.scss";

const pageSize = 10;
type RiskStatusKind = RiskUrgency | RiskResolutionStatus;

const statCards = [
  { filter: "overdue", label: "已到期", Icon: CalendarOutlined },
  { filter: "due_soon", label: "7 天内到期", Icon: ClockCircleOutlined },
  { filter: "review", label: "验收付款待核对", Icon: FileSearchOutlined },
] as const;
const filters = [
  { value: "all", label: "全部" },
  { value: "expiry", label: "合同到期" },
  { value: "review", label: "验收付款待核对" },
] as const;

type RiskFilter = typeof filters[number]["value"] | typeof statCards[number]["filter"] | "reminders" | "reassign";
type DashboardView = "pending" | "processed";
type LoadResult = { data: RiskDashboard } | { message: string };
type ProcessedResult = { items: ProcessedRisk[] } | { message: string };
type ResolutionError = { message: string; refresh?: boolean };

const reassignmentReasons = {
  disabled: "负责人账号已停用",
  read_only: "负责人已改为只读",
  unavailable: "负责人账号不可用",
};

function matchesFilter(item: RiskItem, filter: RiskFilter) {
  if (filter === "all") return true;
  if (filter === "expiry") return item.kind === "contract_expiry";
  if (filter === "reminders") return item.remindMe === true;
  if (filter === "reassign") return Boolean(item.reassignmentReason);
  return item.urgency === filter;
}

function RiskStatus({ status }: Readonly<{ status: RiskStatusKind }>) {
  return <span className={`risk-status risk-status--${status}`}>{statusLabels[status]}</span>;
}

function ProcessedTime({ value }: Readonly<{ value: string }>) {
  return <time dateTime={value}>{localDateTime.format(new Date(value))}</time>;
}

function RiskDetail({ item, pending, error, onClose, onAction, onRefresh }: Readonly<{
  item?: RiskItem | ProcessedRisk;
  pending?: RiskAction;
  error?: ResolutionError;
  onClose: () => void;
  onAction: (action: RiskAction, assigneeId?: string) => void;
  onRefresh: () => void;
}>) {
  const pendingItem = item && "canResolve" in item ? item : undefined;
  const processedItem = item && "status" in item ? item : undefined;
  const canResolve = pendingItem?.kind === "acceptance_payment_review" && pendingItem.canResolve;
  const expiry = pendingItem?.kind === "contract_expiry" && (pendingItem.canAssign || pendingItem.canResolve)
    ? pendingItem : undefined;
  const canUndo = processedItem?.canUndo;
  const actionsDisabled = Boolean(pending || error?.refresh);
  const assigneeName = useRef<HTMLElement>(null);
  useEffect(() => {
    // The assignment controls can disappear after a handoff. Keep focus in the drawer.
    if (pending === "assign" || pending === "unassign") assigneeName.current?.focus({ preventScroll: true });
  }, [pending]);
  return (
    <Drawer className="risk-detail" title={item?.title ?? "待办依据"} open={Boolean(item)} onClose={onClose}
      width="min(100%, 540px)" closable={!pending} maskClosable={!pending} keyboard={!pending}
      footer={expiry ? <ExpiryControls key={`${expiry.id}:${expiry.version}:${expiry.assigneeId}:${expiry.assignedAt}`}
        item={expiry} pending={pending} disabled={actionsDisabled} onAction={onAction} />
        : (canResolve || canUndo) && <div className="risk-detail__actions">
        {canResolve && <>
          <Button htmlType="button" onClick={() => onAction("false_positive")}
            loading={pending === "false_positive"} disabled={actionsDisabled}>标记误报</Button>
          <Button htmlType="button" type="primary" onClick={() => onAction("reviewed")}
            loading={pending === "reviewed"} disabled={actionsDisabled}>标记已核对</Button>
        </>}
        {canUndo && <Button htmlType="button" onClick={() => onAction("undo")}
          loading={pending === "undo"} disabled={actionsDisabled}>撤销处理</Button>}
      </div>}
    >
      {item && <>
        <RiskStatus status={"status" in item ? item.status : item.urgency} />
        <dl className="risk-detail__metadata">
          <div><dt>资料</dt><dd>{item.documentTitle}</dd></div>
          {item.dueDate && <div><dt>到期日</dt><dd><time dateTime={item.dueDate}>{item.dueDate}</time></dd></div>}
          {item.kind === "contract_expiry" && <div>
            <dt>负责人</dt><dd ref={assigneeName} tabIndex={-1}>{item.assigneeName || "未指定"}</dd>
          </div>}
          {processedItem && <>
            <div><dt>处理人</dt><dd>{processedItem.actorName || "未记录"}</dd></div>
            <div><dt>处理时间</dt><dd><ProcessedTime value={processedItem.processedAt} /></dd></div>
          </>}
        </dl>
        {pendingItem?.reassignmentReason && <Alert className="risk-detail__reassignment"
          type="warning" showIcon message={`${reassignmentReasons[pendingItem.reassignmentReason]}，请改派给有编辑权限的账号。`} />}
        <h2>触发依据</h2>
        {pendingItem && <p className="risk-detail__summary">{pendingItem.summary}</p>}
        {item.evidence.length ? <ul className="risk-detail__evidence">
          {item.evidence.map(({ quote, sourceUrl }) => (
            <li key={sourceUrl ?? quote}>
              <blockquote>{quote}</blockquote>
              {sourceUrl?.startsWith("/human-loop/") && sourceUrl.includes("#") ? (
                <a href={sourceUrl} target="_blank" rel="noopener noreferrer" aria-label="在新标签页查看原文">
                  查看原文 <ExportOutlined aria-hidden="true" />
                </a>
              ) : <p className="risk-detail__source-unavailable">当前无法定位到该版本原文。</p>}
            </li>
          ))}
        </ul> : <p className="risk-detail__summary">该版本的原文依据暂不可用。</p>}
        <RiskItemHistory key={`${item.id}:${item.version}:${pendingItem?.assigneeId}`} scope={item} />
        {error && <Alert className="risk-detail__resolution-error" type="warning" showIcon message={error.message}
          action={error.refresh && <Button size="small" onClick={onRefresh}>
            {processedItem ? "刷新记录" : "刷新待办"}
          </Button>} />}
      </>}
    </Drawer>
  );
}

export default function DashboardPage() {
  const [result, setResult] = useState<LoadResult>();
  const [processedResult, setProcessedResult] = useState<ProcessedResult>();
  const [request, setRequest] = useState(0);
  const [overviewRevision, setOverviewRevision] = useState(0);
  const [historyRequest, setHistoryRequest] = useState(0);
  const [view, setView] = useState<DashboardView>("pending");
  const [selectedFilter, setFilter] = useState<RiskFilter>("all");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<RiskItem | ProcessedRisk>();
  const [eventsOpen, setEventsOpen] = useState(false);
  const [pending, setPending] = useState<RiskAction>();
  const [resolutionError, setResolutionError] = useState<ResolutionError>();
  const [notice, setNotice] = useState<string>();
  const actionRequest = useRef<AbortController | null>(null);
  const overviewRequest = useRef<AbortController | null>(null);
  const refreshAfterAction = useRef(false);
  const dashboard = result && "data" in result ? result.data : undefined;
  const scanning = (dashboard?.coverage.pending ?? 0) > 0;

  useEffect(() => () => actionRequest.current?.abort(), []);

  useEffect(() => subscribeRiskReminders(change => {
    // Unlike routine polling, an explicit invalidation must reach background tabs.
    if (actionRequest.current) {
      refreshAfterAction.current = true;
      return;
    }
    if (change === "resolution") setRequest(value => value + 1);
    else setOverviewRevision(value => value + 1);
  }), []);

  useEffect(() => {
    const controller = new AbortController();
    overviewRequest.current = controller;
    const signal = sessionRequestSignal(controller.signal);
    void risksApi.list(signal).then(response => {
      if (signal.aborted) return;
      if (response.success) {
        setResult({ data: response.data });
        setSelected(previous => {
          if (previous?.kind !== "contract_expiry" || !("canResolve" in previous)) return previous;
          // Update access warnings without rebinding an open action to a different assignment.
          return response.data.items.find(item => item.id === previous.id && item.version === previous.version
            && item.assigneeId === previous.assigneeId && item.assignedAt === previous.assignedAt) ?? previous;
        });
      } else setResult({ message: response.status === 403 ? "当前账号无权查看风险待办。" : "风险待办暂时无法加载，请刷新后重试。" });
    }).catch(() => {
      if (!signal.aborted) setResult({ message: "风险待办暂时无法加载，请刷新后重试。" });
    }).finally(() => {
      if (overviewRequest.current === controller) overviewRequest.current = null;
    });
    return () => controller.abort();
  }, [request, overviewRevision]);

  useEffect(() => {
    if (!result || selected || eventsOpen || pending) return;
    const midnight = new Date();
    midnight.setHours(24, 0, 1, 0);
    function checkUpdates() {
      if (document.hidden || actionRequest.current || overviewRequest.current) return;
      // A scan update only needs the overview, not the full history.
      if (scanning) setOverviewRevision(value => value + 1);
      else setRequest(value => value + 1);
    }
    const delay = scanning ? 2_000 : Math.min(5 * 60_000, midnight.getTime() - Date.now());
    const timer = window.setTimeout(checkUpdates, delay);
    document.addEventListener("visibilitychange", checkUpdates);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", checkUpdates);
    };
  }, [result, scanning, selected, eventsOpen, pending]);

  useEffect(() => {
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    void risksApi.processed(signal).then(response => {
      if (signal.aborted) return;
      if (response.success) setProcessedResult({ items: response.data.items });
      else setProcessedResult({ message: response.status === 403 ? "当前账号无权查看处理记录。" : "处理记录暂时无法加载，请刷新后重试。" });
    }).catch(() => {
      if (!signal.aborted) setProcessedResult({ message: "处理记录暂时无法加载，请刷新后重试。" });
    });
    return () => controller.abort();
  }, [request, historyRequest]);

  const items = dashboard?.items ?? [];
  const reminders = items.filter(item => item.remindMe);
  const overdueCount = reminders.filter(item => item.urgency === "overdue").length;
  const dueSoonCount = reminders.length - overdueCount;
  const reassignCount = items.filter(item => item.reassignmentReason).length;
  const filter = (selectedFilter === "reminders" && !reminders.length) || (selectedFilter === "reassign" && !reassignCount)
    ? "all" : selectedFilter;
  const filtered = items.filter(item => matchesFilter(item, filter));
  const processed = view === "processed";
  const ready = processed ? processedResult : result;
  const processedItems = processedResult && "items" in processedResult ? processedResult.items : undefined;
  const records = processed ? processedItems ?? [] : filtered;
  const currentPage = Math.min(page, Math.max(1, Math.ceil(records.length / pageSize)));
  const visible = records.slice((currentPage - 1) * pageSize, currentPage * pageSize);

  function chooseView(value: DashboardView) {
    if (view === value || actionRequest.current) return;
    setSelected(undefined);
    setPage(1);
    setResolutionError(undefined);
    if (value === "processed") setHistoryRequest(current => current + 1);
    setView(value);
  }

  function chooseFilter(value: RiskFilter) {
    if (actionRequest.current) return;
    chooseView("pending");
    setFilter(value);
    setPage(1);
  }

  function refresh() {
    if (actionRequest.current) return;
    setResult(undefined);
    setProcessedResult(undefined);
    setSelected(undefined);
    setPage(1);
    setResolutionError(undefined);
    setNotice(undefined);
    setRequest(value => value + 1);
  }

  function select(itemId: string | undefined, sourceView: DashboardView = view) {
    if (actionRequest.current) return;
    setResolutionError(undefined);
    // Keep the version and assignee originally shown until the drawer is dismissed or saved.
    const source = sourceView === "processed" ? processedItems : items;
    setSelected(source?.find(item => item.id === itemId));
  }

  async function submitRiskAction(action: RiskAction, assigneeId?: string) {
    const item = selected;
    if (!item || actionRequest.current || resolutionError?.refresh) return;
    const undo = action === "undo";
    const assignment = action === "assign" || action === "unassign";
    let send: (signal: AbortSignal) => ReturnType<typeof risksApi.undo>;
    if (undo) {
      if (!("status" in item) || !item.canUndo) return;
      send = signal => risksApi.undo(item, signal);
    } else if (assignment) {
      if (!("canAssign" in item) || !item.canAssign || item.kind !== "contract_expiry") return;
      if (action === "unassign") {
        if (!item.assigneeId || !item.assignedAt) return;
        send = signal => risksApi.unassign(item, signal);
      } else {
        if (!assigneeId) return;
        send = signal => risksApi.assign(item, assigneeId, signal);
      }
    } else {
      if (!("canResolve" in item) || !item.canResolve) return;
      const expiryAction = action === "renewed" || action === "terminated";
      if (expiryAction !== (item.kind === "contract_expiry")) return;
      send = signal => risksApi.resolve(item, action, signal);
    }
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    const operation = undo ? "撤销" : action === "assign" ? "负责人保存" : action === "unassign" ? "取消分派" : "处理";
    const retryMessage = `${operation}结果未确认，请重试。`;
    actionRequest.current = controller;
    setPending(action);
    setResolutionError(undefined);
    setNotice(undefined);
    try {
      const response = await send(signal);
      if (signal.aborted) return;
      if (!response.success) {
        switch (response.status) {
          case 403:
            setResolutionError({
              message: undo ? "当前账号无权撤销这条处理记录。" : "当前账号无权处理这条待办。",
              refresh: true,
            });
            break;
          case 404:
          case 409:
          case 422:
            setResolutionError({
              message: undo ? "处理记录或合同版本已变化，请刷新后查看最新状态。"
                : item.kind === "contract_expiry" ? "负责人、待办或合同版本已变化，请刷新后查看最新状态。"
                : "这条待办或合同版本已变化，请刷新后查看最新状态。",
              refresh: true,
            });
            break;
          default:
            setResolutionError({ message: retryMessage });
        }
        return;
      }
      if (item.kind === "contract_expiry") notifyRiskReminders(assignment ? "assignment" : "resolution");
      overviewRequest.current?.abort();
      if (assignment) {
        const success = action === "unassign" ? "已取消分派" : "已保存负责人";
        const refreshed = await risksApi.list(signal).catch(() => null);
        if (signal.aborted) return;
        if (!refreshed?.success) {
          setResolutionError({ message: `${success}，请刷新待办查看最新状态。`, refresh: true });
          return;
        }
        setResult({ data: refreshed.data });
        setSelected(refreshed.data.items.find(current => current.id === item.id && current.version === item.version));
        setNotice(`${success}。`);
        return;
      }
      setSelected(undefined);
      if (undo) {
        setResult(undefined);
        setProcessedResult(undefined);
        setRequest(value => value + 1);
        setNotice("已撤销处理，该事项已回到待办。");
      } else {
        setResult(current => current && "data" in current ? {
          data: {
            ...current.data,
            items: current.data.items.filter(candidate => candidate.id !== item.id || candidate.version !== item.version),
          },
        } : current);
        setProcessedResult(undefined);
        setHistoryRequest(value => value + 1);
        setNotice(item.kind === "contract_expiry" ? `合同${statusLabels[action]}。` : `已标记为${statusLabels[action]}。`);
      }
    } catch {
      if (!signal.aborted) setResolutionError({ message: retryMessage });
    } finally {
      actionRequest.current = null;
      if (!signal.aborted) {
        setPending(undefined);
        if (refreshAfterAction.current) {
          refreshAfterAction.current = false;
          setRequest(value => value + 1);
        }
      }
    }
  }

  return (
    <ConfigProvider theme={workspaceSurfaceTheme}>
      <main className="risk-dashboard">
        <div className="risk-dashboard__top">
          <div className="risk-dashboard__content">
            <header className="risk-dashboard__header">
              <h1>Dashboard</h1>
              <button className="risk-dashboard__refresh" type="button" onClick={refresh} disabled={!ready || Boolean(pending)}>
                <SyncOutlined aria-hidden="true" /> 刷新
              </button>
            </header>
          </div>
        </div>
        <div className="risk-dashboard__scroll">
          <div className="risk-dashboard__content">
            {reassignCount > 0 && <button type="button" className="risk-dashboard__reassign"
              aria-pressed={!processed && filter === "reassign"} disabled={Boolean(pending)}
              onClick={() => chooseFilter(!processed && filter === "reassign" ? "all" : "reassign")}>
              <UserSwitchOutlined aria-hidden="true" />
              <span aria-live="polite">
                <strong>有 {reassignCount} 份合同需改派</strong>
                <span>原负责人已无法处理到期事项</span>
              </span>
              <span>{!processed && filter === "reassign" ? "查看全部" : "查看待办"} <RightOutlined aria-hidden="true" /></span>
            </button>}
            {reminders.length > 0 && <button type="button" className="risk-dashboard__reminder"
              aria-pressed={!processed && filter === "reminders"} disabled={Boolean(pending)}
              onClick={() => chooseFilter(!processed && filter === "reminders" ? "all" : "reminders")}>
              <BellOutlined aria-hidden="true" />
              <span aria-live="polite">
                <strong>我的到期提醒</strong>
                {dueSoonCount > 0 && <span>{dueSoonCount} 份合同将在 7 天内到期</span>}
                {overdueCount > 0 && <span>{overdueCount} 份合同已到期</span>}
              </span>
              <span>{!processed && filter === "reminders" ? "查看全部" : "查看待办"} <RightOutlined aria-hidden="true" /></span>
            </button>}
            <section className="risk-dashboard__stats" aria-label="风险统计">
              {statCards.map(({ filter: value, label, Icon }) => (
                <button className={`risk-dashboard__stat risk-dashboard__stat--${value}`} type="button" key={value}
                  onClick={() => chooseFilter(!processed && filter === value ? "all" : value)}
                  aria-pressed={!processed && filter === value} disabled={!dashboard || Boolean(pending)}>
                  <span className="risk-dashboard__stat-label">{label}</span>
                  <span className="risk-dashboard__stat-icon" aria-hidden="true"><Icon /></span>
                  <strong>{dashboard && (!scanning || dashboard.coverage.scanned) ? items.filter(item => item.urgency === value).length : "—"}</strong>
                </button>
              ))}
            </section>

            <div className="risk-dashboard__workspace">
              <section className="risk-dashboard__panel" aria-labelledby="risk-dashboard-tasks" aria-busy={!ready}>
                <header className="risk-dashboard__panel-header">
                  <h2 id="risk-dashboard-tasks">{processed ? "处理记录" : "风险待办"}</h2>
                  <button className="risk-dashboard__events" type="button" aria-haspopup="dialog"
                    onClick={() => setEventsOpen(true)} disabled={Boolean(pending)}>
                    <HistoryOutlined aria-hidden="true" />操作历史
                  </button>
                  <div className="risk-dashboard__views" role="group" aria-label="风险记录视图">
                    <button type="button" aria-pressed={!processed} onClick={() => chooseView("pending")} disabled={Boolean(pending)}>待办</button>
                    <button type="button" aria-pressed={processed} onClick={() => chooseView("processed")} disabled={Boolean(pending)}>已处理</button>
                  </div>
                </header>
                {!processed && <div className="risk-dashboard__filter-bar">
                  <div className="risk-dashboard__filters" role="group" aria-label="筛选风险待办">
                    {filters.map(({ value, label }) => (
                      <button type="button" key={value} aria-pressed={filter === value} disabled={!dashboard || Boolean(pending)} onClick={() => chooseFilter(value)}>{label}</button>
                    ))}
                  </div>
                </div>}

                {!ready && <div className="risk-dashboard__feedback" role="status"><Spin size="small" /> {processed ? "正在加载处理记录…" : "正在加载风险待办…"}</div>}
                {ready && "message" in ready && <Alert className="risk-dashboard__alert" type="error" showIcon message={ready.message} />}
                {notice && <Alert className="risk-dashboard__alert" type="success" showIcon message={notice} role="status" />}
                {processed && processedItems?.length === 0 && <div className="risk-dashboard__feedback">
                  <FileSearchOutlined aria-hidden="true" /><span>暂无处理记录。</span>
                </div>}
                {!processed && dashboard && records.length === 0 && <div className="risk-dashboard__feedback">
                  <FileSearchOutlined aria-hidden="true" />
                  <span>{scanning ? "正在识别合同风险，待办会自动更新。"
                    : filter !== "all" ? "该筛选条件下暂无待办。" : dashboard.coverage.scanned ? "暂无风险待办。" : "暂无已扫描的合同。"}</span>
                  {filter !== "all" && <button className="risk-dashboard__text-action" type="button" onClick={() => chooseFilter("all")}>查看全部</button>}
                  {filter === "all" && !scanning && !dashboard.coverage.scanned && <Link className="risk-dashboard__text-action" to="/files-center">打开 Data Bank</Link>}
                </div>}
                {visible.length > 0 && <>
                  <div className={`risk-dashboard__row risk-dashboard__row--header${processed ? " risk-dashboard__row--processed" : ""}`} aria-hidden="true">
                    <span>事项</span><span>{processed ? "处理结果" : "状态"}</span>
                    {processed ? <><span>处理人</span><span>处理时间</span></> : <span>到期日</span>}
                    <span>依据</span>
                  </div>
                  <ul className="risk-dashboard__list">
                    {visible.map(item => <li key={item.id}>
                      <button className={`risk-dashboard__row risk-dashboard__row--action${processed ? " risk-dashboard__row--processed" : ""}`}
                        type="button" onClick={() => select(item.id)} aria-haspopup="dialog">
                        <span className="risk-dashboard__item">
                          <strong>{item.documentTitle}</strong>
                          <span>{item.title}{item.kind === "contract_expiry" && ` · 负责人 ${item.assigneeName || "未指定"}`}
                            {"reassignmentReason" in item && item.reassignmentReason &&
                              <strong className="risk-dashboard__needs-reassignment">需改派</strong>}
                          </span>
                        </span>
                        <RiskStatus status={"status" in item ? item.status : item.urgency} />
                        {"status" in item ? <>
                          <span className="risk-dashboard__processor">{item.actorName || "未记录"}</span>
                          <span className="risk-dashboard__processed-time"><ProcessedTime value={item.processedAt} /></span>
                        </> : <span className="risk-dashboard__due">
                          {item.dueDate ? <time dateTime={item.dueDate}>{item.dueDate}</time> : <span aria-hidden="true">—</span>}
                        </span>}
                        <span className="risk-dashboard__open"><span>查看依据</span><RightOutlined aria-hidden="true" /></span>
                      </button>
                    </li>)}
                  </ul>
                  <footer className="risk-dashboard__footer">
                    <span role="status">共 {records.length} {processed ? "条处理记录" : "项待办"}</span>
                    {records.length > pageSize && <Pagination size="small" current={currentPage} pageSize={pageSize} total={records.length}
                      showSizeChanger={false} onChange={setPage} />}
                  </footer>
                </>}
              </section>
              <DashboardSideRail items={items} coverage={dashboard?.coverage} dateReviews={dashboard?.dateReviews}
                overviewUnavailable={Boolean(result && "message" in result)}
                processedItems={processedItems} processedUnavailable={Boolean(processedResult && "message" in processedResult)}
                onOpenRisk={itemId => select(itemId, "pending")} onOpenProcessed={itemId => select(itemId, "processed")}
                onOpenHistory={() => chooseView("processed")} disabled={Boolean(pending)} />
            </div>
          </div>
        </div>
      </main>
      <RiskDetail item={selected} pending={pending} error={resolutionError} onClose={() => select(undefined)}
        onAction={(action, assigneeId) => void submitRiskAction(action, assigneeId)} onRefresh={refresh} />
      <RiskEventHistory open={eventsOpen} onClose={() => setEventsOpen(false)} />
    </ConfigProvider>
  );
}
