import { Outlet } from 'react-router-dom';
import '../assets/styles/workspace-theme.css';
import '../assets/styles/operations-base.css';
import '../assets/styles/pages/search.css';
import '../assets/styles/pages/flows.css';
import '../assets/styles/operations-shell.css';

export default function OperationsLayout() {
  return <div className="loop-workspace"><Outlet /></div>;
}
