export const LoadingStatus = {
  loading: 'loading',
  loaded: 'loaded',
  error: 'error',
} as const;

export type LoadingStatus = typeof LoadingStatus[keyof typeof LoadingStatus];
