import { CalendarOutlined, FileSearchOutlined, HistoryOutlined, RightOutlined } from "@ant-design/icons";
import type { ProcessedRisk, RiskDashboard, RiskItem } from "@/services/risks-api";
import { statusLabels } from "./risk-status";
import "./dashboard-side-rail.scss";

type DueStatus = "due_soon" | "overdue" | "upcoming";
type Deadline = RiskItem & { dueDate: string; urgency: DueStatus };

interface DashboardSideRailProps {
  items: RiskItem[];
  processedItems?: ProcessedRisk[];
  processedUnavailable: boolean;
  coverage?: RiskDashboard["coverage"];
  dateReviews?: RiskDashboard["dateReviews"];
  overviewUnavailable?: boolean;
  disabled?: boolean;
  onOpenRisk: (itemId: string) => void;
  onOpenHistory: () => void;
  onOpenProcessed: (itemId: string) => void;
}

const deadlineOrder: Record<DueStatus, number> = { overdue: 0, due_soon: 1, upcoming: 2 };
const recentDate = new Intl.DateTimeFormat("zh-CN", {
  month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

function isDeadline(item: RiskItem): item is Deadline {
  return item.kind === "contract_expiry" && item.dueDate !== null && item.urgency !== "review";
}

function DeadlineDate({ date }: Readonly<{ date: string }>) {
  const [year, month, day] = date.split("-");
  return (
    <time className="risk-side-rail__date" dateTime={date} aria-label={date} title={date}>
      <span>{Number(month)}月</span>
      <strong>{day}</strong>
      {Number(year) !== new Date().getFullYear() && <span>{year}</span>}
    </time>
  );
}

function RecentTime({ value }: Readonly<{ value: string }>) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return <span>时间未记录</span>;
  const fullDate = date.toLocaleString("zh-CN");
  return <time dateTime={value} title={fullDate} aria-label={fullDate}>{recentDate.format(date)}</time>;
}

export default function DashboardSideRail({
  items, processedItems, processedUnavailable, coverage, dateReviews, overviewUnavailable, disabled,
  onOpenRisk, onOpenHistory, onOpenProcessed,
}: Readonly<DashboardSideRailProps>) {
  const deadlines = items.filter(isDeadline).sort((a, b) =>
    deadlineOrder[a.urgency] - deadlineOrder[b.urgency]
    || (a.urgency === "overdue" ? b.dueDate.localeCompare(a.dueDate) : a.dueDate.localeCompare(b.dueDate)),
  );
  const recent = processedItems?.slice(0, 3);
  const pending = coverage?.pending ?? 0;
  const totalContracts = coverage ? coverage.scanned + coverage.unavailable + pending : 0;
  const scannedShare = coverage && totalContracts > 0 ? 100 * coverage.scanned / totalContracts : 0;

  return (
    <aside className="risk-side-rail" aria-label="合同日程和处理概况">
      <section className="risk-side-rail__card" aria-labelledby="risk-side-deadlines">
        <div className="risk-side-rail__header">
          <span className="risk-side-rail__icon" aria-hidden="true"><CalendarOutlined /></span>
          <h2 id="risk-side-deadlines">到期日程</h2>
        </div>
        {deadlines.length > 0 ? (
          <ul className="risk-side-rail__list">
            {deadlines.slice(0, 4).map(item => (
              <li key={item.id}>
                <button type="button" className="risk-side-rail__row" aria-haspopup="dialog" disabled={disabled}
                  onClick={() => onOpenRisk(item.id)}>
                  <DeadlineDate date={item.dueDate} />
                  <span className="risk-side-rail__row-copy">
                    <strong className="risk-side-rail__title" title={item.documentTitle}>{item.documentTitle}</strong>
                    <span className={`risk-side-rail__deadline risk-side-rail__deadline--${item.urgency}`}>
                      {statusLabels[item.urgency]}
                    </span>
                  </span>
                  <RightOutlined className="risk-side-rail__chevron" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="risk-side-rail__empty">
          {overviewUnavailable ? "到期日程暂时无法加载。" : pending > 0 ? "正在识别合同到期日…"
            : dateReviews?.length ? "暂无可确定的到期日。" : coverage ? "当前没有合同到期事项。" : "正在加载到期日程…"}
        </p>}
        {dateReviews && dateReviews.length > 0 && (
          <details className="risk-side-rail__date-review">
            <summary>到期日待核对 · {dateReviews.length} 条</summary>
            <p>期限表述不明确或到期日有冲突，请查看原文核对。以下条款未计入提醒。</p>
            <ul className="risk-side-rail__list">
              {dateReviews.map(({ documentTitle, sourceUrl, quote }) => (
                <li key={sourceUrl}>
                  <a className="risk-side-rail__row" href={sourceUrl} target="_blank" rel="noopener noreferrer">
                    <span className="risk-side-rail__row-copy">
                      <strong className="risk-side-rail__title" title={documentTitle}>{documentTitle}</strong>
                      <span>{quote}</span>
                    </span>
                    <RightOutlined className="risk-side-rail__chevron" aria-hidden="true" />
                  </a>
                </li>
              ))}
            </ul>
          </details>
        )}
      </section>

      <section className="risk-side-rail__card" aria-labelledby="risk-side-coverage">
        <div className="risk-side-rail__header">
          <span className="risk-side-rail__icon" aria-hidden="true"><FileSearchOutlined /></span>
          <h2 id="risk-side-coverage">扫描覆盖</h2>
        </div>
        {coverage ? (
          <>
            {totalContracts > 0 && <div className="risk-side-rail__coverage-bar" aria-hidden="true">
              <span style={{ width: `${scannedShare}%` }} />
            </div>}
            <p className="risk-side-rail__coverage risk-dashboard__coverage" role="status">
              已扫描 <strong>{coverage.scanned}</strong> 份合同
              {pending > 0 && <> · <strong>{pending}</strong> 份识别中</>}
              {coverage.unavailable > 0 && <> · <strong>{coverage.unavailable}</strong> 份暂无法扫描</>}
            </p>
          </>
        ) : <p className="risk-side-rail__empty">
          {overviewUnavailable ? "扫描数据暂时无法加载。" : "正在加载扫描数据…"}
        </p>}
      </section>

      <section className="risk-side-rail__card" aria-labelledby="risk-side-history">
        <div className="risk-side-rail__header">
          <span className="risk-side-rail__icon" aria-hidden="true"><HistoryOutlined /></span>
          <h2 id="risk-side-history">最近处理</h2>
          <button type="button" className="risk-side-rail__text-action" onClick={onOpenHistory} disabled={disabled}>
            全部记录 <RightOutlined aria-hidden="true" />
          </button>
        </div>
        {recent && recent.length > 0 ? (
          <ul className="risk-side-rail__list">
            {recent.map(item => (
              <li key={item.id}>
                <button type="button" className="risk-side-rail__row" aria-haspopup="dialog"
                  onClick={() => onOpenProcessed(item.id)} disabled={disabled}>
                  <span className="risk-side-rail__row-copy">
                    <strong className="risk-side-rail__title" title={item.documentTitle}>{item.documentTitle}</strong>
                    <span className="risk-side-rail__byline">
                      <span>{item.actorName || "处理人未记录"}</span>
                      <RecentTime value={item.processedAt} />
                    </span>
                  </span>
                  <span className={`risk-side-rail__result risk-side-rail__result--${item.status}`}>
                    {statusLabels[item.status]}
                  </span>
                  <RightOutlined className="risk-side-rail__chevron" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        ) : <p className="risk-side-rail__empty">
          {processedUnavailable ? "处理记录暂时无法加载。" : recent ? "暂无处理记录。" : "正在加载处理记录…"}
        </p>}
      </section>
    </aside>
  );
}
