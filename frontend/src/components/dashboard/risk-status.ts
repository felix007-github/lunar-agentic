import type { RiskResolutionStatus, RiskUrgency } from "@/services/risks-api";

export type RiskAction = RiskResolutionStatus | "assign" | "undo";

export const statusLabels: Record<RiskUrgency | RiskResolutionStatus, string> = {
  overdue: "已到期",
  due_soon: "7 天内到期",
  review: "待核对",
  upcoming: "未到期",
  reviewed: "已核对",
  false_positive: "误报",
  renewed: "已续签",
  terminated: "已终止",
};
