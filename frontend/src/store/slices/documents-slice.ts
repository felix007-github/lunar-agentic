import { createSlice, createAsyncThunk, type PayloadAction } from "@reduxjs/toolkit";
import type { DocumentListState } from "@/types/documents";
import type { LibraryList, LibraryQuery } from "@/types/library";
import { libraryApi } from "@/services/library-api";

export const fetchFileList = createAsyncThunk<LibraryList, LibraryQuery>(
  "filesCenter/fetchFileList",
  async (params, thunkAPI) => {
    const response = await libraryApi.list(params, thunkAPI.signal);
    if (!response.success || !response.data) {
      return thunkAPI.rejectWithValue(response.message || "资料库加载失败，请重试。");
    }
    return response.data;
  },
);

const initialState: DocumentListState & { requestId?: string } = {
  loading: false, tabledata: [], total: 0,
  counts: { file: 0, reference: 0 }, uploaderNames: [], error: "",
};

const filesCenterSlice = createSlice({
  name: "filesCenter",
  initialState,
  reducers: {
    removeDeletedRow(state, action: PayloadAction<string>) {
      const removed = state.tabledata?.find(item => item.id === action.payload);
      if (removed) {
        state.tabledata = state.tabledata?.filter(item => item.id !== removed.id);
        state.total = Math.max(0, state.total - 1);
      }
      // A list request started before the deletion can still contain the row.
      state.requestId = undefined;
      state.loading = false;
    },
  },
  extraReducers: builder => {
    builder
      .addCase(fetchFileList.pending, (state, action) => {
        state.requestId = action.meta.requestId;
        state.loading = true;
        state.error = "";
      })
      .addCase(fetchFileList.fulfilled, (state, action) => {
        if (state.requestId !== action.meta.requestId) return;
        state.requestId = undefined;
        state.loading = false;
        state.tabledata = action.payload.items.map(item => ({ ...item, key: item.id }));
        state.total = action.payload.total;
        state.counts = action.payload.counts ?? { file: 0, reference: 0 };
        if (action.payload.uploaderNames) state.uploaderNames = action.payload.uploaderNames;
      })
      .addCase(fetchFileList.rejected, (state, action) => {
        if (state.requestId !== action.meta.requestId) return;
        state.requestId = undefined;
        state.loading = false;
        if (!action.meta.aborted) state.error = typeof action.payload === "string"
          ? action.payload : "资料库加载失败，请重试。";
      });
  },
});

export const { removeDeletedRow } = filesCenterSlice.actions;
export default filesCenterSlice.reducer;
