import { Avatar, Button, Tag, Tooltip, type TableProps } from "antd";
import { UserOutlined } from "@ant-design/icons";
import type { DocumentListRow } from "@/types/documents";
import type { LibraryDocumentTypeFilter, LibraryIndexStatus, LibraryIndexStatuses, LibraryIntakeSourceFilter } from "@/types/library";
import { LibraryItemActions } from "@/components/library/LibraryItemActions";
import { LibraryCheckboxFilter, LibraryTextFilter } from "@/components/library/LibraryColumnFilters";
import { formatTime } from "@/utils/date-time";
import { libraryDocumentTypeNames, libraryDocumentTypeOptions } from "@/models/library-document-types";
import { fileTypeName, intakeSourceName, intakeSourceOptions } from "./document-column-definitions";

const documentTypeOptions = [...libraryDocumentTypeOptions, { value: "uncategorized", label: "未分类" }] as const;
const indexStatusLabels: Record<LibraryIndexStatus, { label: string; color?: string; title?: string }> = {
  queued: { label: "排队中", color: "gold" },
  building: { label: "构建中", color: "processing" },
  ready: { label: "已就绪", color: "success" },
  failed: { label: "失败", color: "error" },
  "no-text": { label: "未提取到正文" },
  disabled: { label: "向量索引未启用" },
  unpublished: { label: "未同步", title: "同步资料后可构建索引" },
};

export const tableColumns = (params: {
  idFilter: string;
  titleFilter: string;
  uploaderFilter?: readonly string[];
  uploaderNames: readonly string[];
  documentTypeFilter?: readonly LibraryDocumentTypeFilter[];
  intakeSourceFilter?: readonly LibraryIntakeSourceFilter[];
  indexStatuses?: LibraryIndexStatuses;
  indexRetrying: (id: string) => boolean;
  onRetryIndex: (record: DocumentListRow) => void;
  onIdFilter: (value: string) => void;
  onTitleFilter: (value: string) => void;
  onUploaderFilter: (value?: readonly string[]) => void;
  onDocumentTypeFilter: (value?: readonly LibraryDocumentTypeFilter[]) => void;
  onIntakeSourceFilter: (value?: readonly LibraryIntakeSourceFilter[]) => void;
  onAsk: (record: DocumentListRow) => void;
  onDownload: (record: DocumentListRow) => void;
  onOpen: (record: DocumentListRow) => void;
  onRename: (record: DocumentListRow) => void;
  onDelete: (record: DocumentListRow) => void;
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
    title: <LibraryTextFilter title="Title" inputLabel="Title Keywords" placeholder="Enter title"
      value={params.titleFilter} onChange={params.onTitleFilter} />,
    dataIndex: "title", key: "title",
    render: (_value, record) => <div className="library-record-title">
      <span title={record.title || record.filename}>{record.title || record.filename}</span>
      {record.synthetic && <small>合成演示资料</small>}
    </div>,
  },
  { title: "File Type", dataIndex: "fileType", width: 130, render: fileTypeName },
  {
    title: <LibraryCheckboxFilter title="Type" options={documentTypeOptions}
      value={params.documentTypeFilter} onChange={params.onDocumentTypeFilter} />,
    dataIndex: "documentType", width: 120,
    render: (value: DocumentListRow["documentType"]) => value ? libraryDocumentTypeNames[value] : "未分类",
  },
  {
    title: <LibraryCheckboxFilter title="Uploader" searchLabel="Search uploader"
      options={params.uploaderNames.map(name => ({ value: name, label: name }))}
      value={params.uploaderFilter} onChange={params.onUploaderFilter} />,
    dataIndex: "uploaderName", width: 120, ellipsis: { showTitle: false },
    render: (value: string) => <Tooltip title={value?.trim() || "原始文档"}>
      <span className="library-record-uploader">{value?.trim() || "原始文档"}</span>
    </Tooltip>,
  },
  {
    title: <LibraryCheckboxFilter title="Source" options={intakeSourceOptions}
      value={params.intakeSourceFilter} onChange={params.onIntakeSourceFilter} />,
    dataIndex: "intakeSource", width: 112,
    render: (source: DocumentListRow["intakeSource"]) => <Tag>{intakeSourceName(source)}</Tag>,
  },
  {
    title: "Index Status", key: "indexStatus", width: 140,
    render: (_value, record) => {
      const status = params.indexStatuses?.[record.id];
      const presentation = status ? indexStatusLabels[status] : undefined;
      return presentation ? <div className="library-index-status">
        <Tag color={presentation.color} title={presentation.title}>{presentation.label}</Tag>
        {status === "failed" && record.canRename && <Button type="link" size="small"
          loading={params.indexRetrying(record.id)} aria-label={`重试索引 ${record.title || record.filename}`}
          onClick={() => params.onRetryIndex(record)}>重试</Button>}
      </div> : <span className="library-index-status-placeholder">
        {params.indexStatuses ? "暂无法查询" : "查询中"}
      </span>;
    },
  },
  {
    title: "Last Modified", dataIndex: "updatedAt", width: 130,
    render: (_value, record) => {
      const timestamp = record.lastModifiedAt ?? record.updatedAt;
      const username = record.lastModifiedBy?.trim();
      const initials = username?.split(/[._-]+/).slice(0, 2).map(part => part.charAt(0)).join("").toUpperCase();
      const modifier = username ? `@${username}` : "已有记录暂无修改者";
      return <div className="library-record-modification">
        <Tooltip title={modifier} trigger={["hover", "focus"]}>
          <span className="library-record-modifier" role="img" tabIndex={0}
            aria-label={username ? `最后修改者 ${modifier}` : modifier}>
            <Avatar size={32} aria-hidden="true" icon={username ? undefined : <UserOutlined />}
              className={username ? "library-modifier-avatar" : "library-modifier-avatar library-modifier-avatar--unknown"}>
              {initials}
            </Avatar>
          </span>
        </Tooltip>
        {timestamp
          ? <time className="library-record-date" dateTime={timestamp}>
            <span>{formatTime(timestamp, "YYYY-MM-DD")}</span>
            <span>{formatTime(timestamp, "HH:mm:ss")}</span>
          </time>
          : <span className="library-record-date">—</span>}
      </div>;
    },
  },
  {
    title: "Action", key: "action", fixed: "right", width: 130, align: "center",
    render: (_value, record) => <LibraryItemActions item={record}
      onOpen={() => params.onOpen(record)} onAsk={() => params.onAsk(record)} onDownload={() => params.onDownload(record)} onRename={() => params.onRename(record)}
      onDelete={() => params.onDelete(record)} />,
  },
];
