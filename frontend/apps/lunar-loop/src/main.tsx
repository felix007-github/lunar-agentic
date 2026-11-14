import { createRoot } from 'react-dom/client';
import { BrowserRouter, NavLink, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { SearchPage } from './pages/SearchPage';
import { FlowsPage } from './pages/FlowsPage';
import '@mache-hangar/components/styles.css';
import './styles/base.css';
import './styles/search.css';
import './styles/flows.css';
import './styles/shell.css';

function LegacyRoute() {
  const location = useLocation();
  return <Navigate replace to={{ pathname: '/flows', search: location.search }} />;
}

function App() {
  return <>
    <nav className="app-navigation" aria-label="工作台导航">
      <span>Lunar Loop</span>
      <NavLink to="/search">法律搜索</NavLink>
      <NavLink to="/flows">对话流程 · RSI</NavLink>
    </nav>
    <Routes>
      <Route path="/search" element={<SearchPage />} />
      <Route path="/flows" element={<FlowsPage />} />
      <Route path="/" element={<Navigate replace to={{ pathname: '/search', search: window.location.search }} />} />
      {['agent', 'review', 'flow', 'chat', 'memory', 'evolution'].map(path => <Route key={path} path={'/' + path} element={<LegacyRoute />} />)}
      <Route path="*" element={<Navigate replace to="/search" />} />
    </Routes>
  </>;
}

function mount() {
  createRoot(document.getElementById('root')!).render(<BrowserRouter><App /></BrowserRouter>);
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, { once: true });
else mount();
