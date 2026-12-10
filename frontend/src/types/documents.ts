import type { LibraryCounts, LibraryItem } from "./library";

export interface DocumentListRow extends LibraryItem { key: string }

export interface DocumentListState {
  loading: boolean;
  tabledata?: DocumentListRow[];
  total: number;
  counts: LibraryCounts;
  uploaderNames: string[];
  error: string;
}
