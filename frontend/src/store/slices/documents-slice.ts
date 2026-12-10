import { createSlice, createAsyncThunk, type PayloadAction } from '@reduxjs/toolkit';
import { type DocumentListState } from "@/types/documents";
import { getTaskList, type ReviewCaseListItem } from "@/services/documents-api";
import { formatTime } from "@/utils/date-time";

export const fetchFileList = createAsyncThunk<{
  items: ReviewCaseListItem[];
  total: number;
} | undefined, { page: number; size: number }>(
  'filesCenter/fetchFileList',
  async (params, thunkAPI) => {
    try {
      const res = await getTaskList(params);
      const data = res?.data;
      return {
        items: data?.items ?? [],
        total: data?.total ?? 0,
      };
    } catch (err) {
      return thunkAPI.rejectWithValue(err);
    }
  }
);

const initialState: DocumentListState & { requestId?: string } = {
  loading: false,
  tabledata: [],
  total: 0,
};

const filesCenterSlice = createSlice({
  name: 'filesCenter',
  initialState,
  reducers: {
    setLoading: (state, action: PayloadAction<boolean>) => {
      state.loading = action.payload;
    }
  },
  extraReducers: (builder) => {
    builder
      .addCase(fetchFileList.pending, (state, action) => {
        state.requestId = action.meta.requestId;
        state.loading = true;
      })
      .addCase(fetchFileList.fulfilled, (state, action) => {
        if (state.requestId !== action.meta.requestId) return;
        state.requestId = undefined;
        state.loading = false;
        // 把接口返回的数据转化为表格需要的格式
        const items = action.payload?.items ?? [];
        const transformedData = items.map((item, index: number) => ({
          key: String(item.review_case_id ?? index),
          id: item.review_case_id,
          fileName: item.pdf_filename,
          htmlName: item.html_filename,
          created_at: {
            time: formatTime(item.created_at)
          },
          updated_at: {
            time: formatTime(item.update_at)
          }
        }));
        state.tabledata = transformedData as DocumentListState['tabledata'];
        state.total = action.payload?.total ?? 0;
      })
      .addCase(fetchFileList.rejected, (state, action) => {
        if (state.requestId !== action.meta.requestId) return;
        state.requestId = undefined;
        state.loading = false;
      });
  }
});

export const { setLoading } = filesCenterSlice.actions;
export default filesCenterSlice.reducer;
