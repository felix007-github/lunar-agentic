import { Outlet } from 'react-router-dom';
import './styles/base.css';
import './styles/search.css';
import './styles/flows.css';
import './styles/shell.css';

export default function LoopLayout() {
  return <div className="loop-workspace"><Outlet /></div>;
}
