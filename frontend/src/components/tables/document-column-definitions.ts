import type { LibraryIntakeSource, LibraryIntakeSourceFilter } from "@/types/library";

const intakeSourceNames: Record<LibraryIntakeSourceFilter, string> = {
  manual_upload: "手动上传",
  existing_sync: "已有文档同步",
  search_import: "检索导入",
  unrecorded: "来源未记录",
};

export const intakeSourceOptions = Object.entries(intakeSourceNames)
  .map(([value, label]) => ({ value: value as LibraryIntakeSourceFilter, label }));

export function intakeSourceName(source?: LibraryIntakeSource | null) {
  return (source && intakeSourceNames[source]) || intakeSourceNames.unrecorded;
}

export function contentTypeName(contentType: string) {
  if (contentType === "application/vnd.lunar.review") return "PDF / HTML";
  if (contentType === "application/pdf") return "PDF";
  if (contentType.startsWith("text/html")) return "HTML";
  return "文本";
}
