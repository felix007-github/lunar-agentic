import type { LibraryDocumentType } from "@/types/library";

export const libraryDocumentTypeNames: Record<LibraryDocumentType, string> = {
  law: "法律法规",
  case: "判例文书",
  contract: "合同协议",
  report: "研究报告",
  business: "业务文档",
  other: "其他",
};

export const libraryDocumentTypeOptions = Object.entries(libraryDocumentTypeNames)
  .map(([value, label]) => ({ value: value as LibraryDocumentType, label }));
