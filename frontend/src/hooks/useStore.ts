import { useDispatch, useSelector } from 'react-redux';
import type { RootState, AppDispatch } from '../store/index';

// 使用这些 hooks 代替普通的 useDispatch 和 useSelector
export const useAppDispatch = useDispatch.withTypes<AppDispatch>();
export const useAppSelector = useSelector.withTypes<RootState>();
