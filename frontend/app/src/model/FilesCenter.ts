export interface DataType {
  key: string;
  id: string;
  fileName: string;
  htmlName: string;
  type: string;
  created_at: {
    time: string;
    user: string;
  };
  updated_at: {
    time: string;
    user: string;
  };
}

export interface AppState {
  loading: boolean;
  tabledata?: DataType[];
  total: number;
}
