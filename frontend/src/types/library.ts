export type LibrarySource = "file" | "reference";
export type LibraryFilter = LibrarySource | "all";
export type LibraryIntakeSource = "manual_upload" | "existing_sync" | "search_import";
export type LibraryIntakeSourceFilter = LibraryIntakeSource | "unrecorded";
export type LibraryDocumentType = "law" | "case" | "contract" | "report" | "business" | "other";
export type LibraryDocumentTypeFilter = LibraryDocumentType | "uncategorized";
export type LibraryIndexStatus = "queued" | "building" | "ready" | "failed" | "no-text" | "disabled" | "unpublished";
export type LibraryIndexStatuses = Partial<Record<string, LibraryIndexStatus>>;

export interface LibraryOrigin {
  sourceId: string;
  title: string;
  jurisdiction: string;
  year: number;
  topic: string;
  synthetic: boolean;
}

export interface LibraryItem {
  id: string;
  sourceId?: string;
  intakeSource?: LibraryIntakeSource | null;
  title: string;
  filename: string;
  fileType: string;
  size: number;
  createdAt: string;
  updatedAt: string;
  lastModifiedAt?: string | null;
  lastModifiedBy?: string | null;
  uploaderName: string;
  documentType: LibraryDocumentType | null;
  htmlDocumentId?: string;
  synthetic?: boolean;
  sources?: LibraryOrigin[];
  canDelete: boolean;
  canRename: boolean;
  canEdit: boolean;
  canOpenPrivateWorkspace: boolean;
  htmlVersion?: string;
  pdfVersion?: string;
}

export interface LibraryQuery {
  page: number;
  size: number;
  id?: string;
  title?: string;
  uploader?: string;
  uploader_name?: readonly string[];
  document_type?: readonly LibraryDocumentTypeFilter[];
  intake_source?: readonly LibraryIntakeSourceFilter[];
  q?: string;
  source?: LibraryFilter;
}

export type LibraryCounts = Record<LibrarySource, number>;

export interface LibraryList {
  items: LibraryItem[];
  total: number;
  page: number;
  size: number;
  counts: LibraryCounts;
  uploaderNames?: string[];
}

export interface LibraryItemContent {
  item: LibraryItem;
  content: string | null;
}

export interface LibraryUpload {
  items: LibraryItem[];
  skipped: Array<{ filename: string; reason: string }>;
}

export interface LibraryImport {
  files: number;
}
