import { Outlet } from 'react-router-dom';
import '../assets/styles/operations-base.css';
import '../assets/styles/pages/search.css';
import '../assets/styles/operations-shell.css';

export default function OperationsLayout() {
  return <div className="assistant-workspace"><Outlet /></div>;
}
