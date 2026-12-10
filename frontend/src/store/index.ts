import { combineReducers, configureStore, type ThunkAction, type UnknownAction } from '@reduxjs/toolkit';
import filesCenterReducer from './slices/documents-slice';
import chatReducer from './slices/chat-slice';

const applicationReducer = combineReducers({
  filesCenter: filesCenterReducer,
  chat: chatReducer,
});

export const store = configureStore({
  reducer: (state: ReturnType<typeof applicationReducer> | undefined, action: UnknownAction) =>
    applicationReducer(action.type === 'auth/sessionCleared' ? undefined : state, action),
});

export type RootState = ReturnType<typeof store.getState>;
export type AppDispatch = typeof store.dispatch;
export type AppThunk<Return = void> = ThunkAction<Return, RootState, unknown, UnknownAction>;
