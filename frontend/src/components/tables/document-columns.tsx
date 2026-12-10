import { Tag, Tooltip, type TableProps } from "antd";
import type { DocumentListRow } from "@/types/documents";
import type { LibraryDocumentTypeFilter, LibraryIntakeSourceFilter } from "@/types/library";
import { LibraryItemActions } from "@/components/library/LibraryItemActions";
import { LibraryCheckboxFilter, LibraryTextFilter } from "@/components/library/LibraryColumnFilters";
import { formatTime } from "@/utils/date-time";
import { libraryDocumentTypeNames, libraryDocumentTypeOptions } from "@/models/library-document-types";
import { contentTypeName, intakeSourceName, intakeSourceOptions } from "./document-column-definitions";

const documentTypeOptions = [...libraryDocumentTypeOptions, { value: "uncategorized", label: "未分类" }] as const;

export const tableColumns = (params: {
  idFilter: string;
  titleFilter: string;
  uploaderFilter?: readonly string[];
  uploaderNames: readonly string[];
  documentTypeFilter?: readonly LibraryDocumentTypeFilter[];
  intakeSourceFilter?: readonly LibraryIntakeSourceFilter[];
  onIdFilter: (value: string) => void;
  onTitleFilter: (value: string) => void;
  onUploaderFilter: (value?: readonly string[]) => void;
  onDocumentTypeFilter: (value?: readonly LibraryDocumentTypeFilter[]) => void;
  onIntakeSourceFilter: (value?: readonly LibraryIntakeSourceFilter[]) => void;
  onDownload: (record: DocumentListRow) => void;
  onReview: (record: DocumentListRow) => void;
  onRename: (record: DocumentListRow) => void;
  onDelete: (record: DocumentListRow) => void;
  onDeleteReview: (record: DocumentListRow) => void;
}): TableProps<DocumentListRow>["columns"] => [
  {
    title: <LibraryTextFilter title="ID" inputLabel="完整ID" placeholder="输入资料 ID"
      value={params.idFilter} onChange={params.onIdFilter} />,
    dataIndex: "id", width: 110,
    render: (id: DocumentListRow["id"]) => <Tooltip title={id} placement="topLeft" trigger={["hover", "focus"]}
      styles={{ root: { maxWidth: "min(420px, calc(100vw - 24px))" }, body: { overflowWrap: "anywhere" } }}>
      <span className="library-record-id" tabIndex={0}>{id}</span>
    </Tooltip>,
  },
  {
    title: <LibraryTextFilter title="资料名称" inputLabel="资料名称关键词" placeholder="输入资料名称"
      value={params.titleFilter} onChange={params.onTitleFilter} />,
    dataIndex: "title", key: "title",
    render: (_value, record) => <div className="library-record-title">
      <span title={record.title || record.filename}>{record.title || record.filename}</span>
      {record.synthetic && <small>合成演示资料</small>}
    </div>,
  },
  { title: "文件格式", dataIndex: "contentType", width: 150, render: contentTypeName },
  {
    title: <LibraryCheckboxFilter title="文档类型" options={documentTypeOptions}
      value={params.documentTypeFilter} onChange={params.onDocumentTypeFilter} />,
    dataIndex: "documentType", width: 110,
    render: (value: DocumentListRow["documentType"]) => value ? libraryDocumentTypeNames[value] : "未分类",
  },
  {
    title: <LibraryCheckboxFilter title="上传者" searchLabel="搜索上传者"
      options={params.uploaderNames.map(name => ({ value: name, label: name }))}
      value={params.uploaderFilter} onChange={params.onUploaderFilter} />,
    dataIndex: "uploaderName", width: 136, ellipsis: { showTitle: false },
    render: (value: string) => <Tooltip title={value?.trim() || "原始文档"}>
      <span className="library-record-uploader">{value?.trim() || "原始文档"}</span>
    </Tooltip>,
  },
  {
    title: <LibraryCheckboxFilter title="入库来源" options={intakeSourceOptions}
      value={params.intakeSourceFilter} onChange={params.onIntakeSourceFilter} />,
    dataIndex: "intakeSource", width: 112,
    render: (source: DocumentListRow["intakeSource"]) => <Tag>{intakeSourceName(source)}</Tag>,
  },
  {
    title: "更新时间", dataIndex: "updatedAt", width: 170,
    render: (value: string) => <span className="library-record-date">{value ? formatTime(value) : "—"}</span>,
  },
  {
    title: "操作", key: "action", fixed: "right", width: 140, align: "center",
    render: (_value, record) => <LibraryItemActions item={record}
      onReview={() => params.onReview(record)} onDownload={() => params.onDownload(record)} onRename={() => params.onRename(record)}
      onDelete={() => params.onDelete(record)} onDeleteReview={() => params.onDeleteReview(record)} />,
  },
];
