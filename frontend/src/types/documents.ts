export interface DocumentListRow {
  key: string;
  id: string;
  fileName: string;
  htmlName: string;
  created_at: {
    time: string;
    user: string;
  };
  updated_at: {
    time: string;
    user: string;
  };
}

export interface DocumentListState {
  loading: boolean;
  tabledata?: DocumentListRow[];
  total: number;
}
