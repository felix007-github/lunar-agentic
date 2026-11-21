import { configureStore, type ThunkAction, type UnknownAction } from '@reduxjs/toolkit';
import filesCenterReducer from './slices/documents-slice';
import chatReducer from './slices/chat-slice';

export const store = configureStore({
  reducer: {
    filesCenter: filesCenterReducer,
    chat: chatReducer,
  },
});

export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
export type AppThunk<Return = void> = ThunkAction<Return, RootState, unknown, UnknownAction>;
