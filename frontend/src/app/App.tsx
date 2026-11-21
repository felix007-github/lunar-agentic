import PageLoading from "@studio/components/Loading/PageLoading";
import {
  ApartmentOutlined,
  AppstoreOutlined,
  CloseOutlined,
  ExperimentOutlined,
  FileTextOutlined,
  MenuFoldOutlined,
  MenuOutlined,
  MenuUnfoldOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import NProgress from "nprogress";
import { Suspense, useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useMatches } from "react-router-dom";
NProgress.configure({ showSpinner: false });

const navigationCollapsedStorageKey = "lunar-agent-navigation-collapsed-v1";

function getInitialNavigationCollapsed() {
  try {
    return window.localStorage.getItem(navigationCollapsedStorageKey) === "true";
  } catch {
    return false;
  }
}

const LoadingFallback = () => {
  useEffect(() => {
    NProgress.start();
    return () => {
      NProgress.done();
    };
  }, []);

  return <PageLoading startup />;
};

function App() {
  const location = useLocation();
  const matches = useMatches();
  const [collapsed, setCollapsed] = useState(getInitialNavigationCollapsed);
  const [menuLocation, setMenuLocation] = useState<string | null>(null);
  const mobileToggle = useRef<HTMLButtonElement>(null);
  const navigationOpen = menuLocation === location.key;
  const navigation = [
    {
      to: "/files-center",
      label: "文档工作台",
      icon: <FileTextOutlined />,
      active:
        location.pathname === "/files-center" ||
        location.pathname.startsWith("/human-loop/"),
    },
    {
      to: "/search",
      label: "法律搜索",
      icon: <SearchOutlined />,
      active: location.pathname === "/search",
    },
    {
      to: "/flows",
      label: "对话流程 · RSI",
      icon: <ApartmentOutlined />,
      active: location.pathname === "/flows",
    },
    {
      to: "/evaluations",
      label: "评测",
      icon: <ExperimentOutlined />,
      active: location.pathname === "/evaluations",
    },
  ];

  useEffect(() => {
    try {
      window.localStorage.setItem(navigationCollapsedStorageKey, String(collapsed));
    } catch {
      // Navigation remains usable when browser storage is unavailable.
    }
  }, [collapsed]);

  useEffect(() => {
    NProgress.done();
  }, [location]);

  useEffect(() => {
    const title = [...matches]
      .reverse()
      .map((match) => match.handle)
      .find((handle): handle is { title: string } => {
        return (
          typeof handle === "object" &&
          handle !== null &&
          "title" in handle &&
          typeof handle.title === "string"
        );
      })?.title;

    document.title = title ? `${title} - Lunar Agent` : "Lunar Agent";
  }, [matches]);

  return (
    <div
      className={`app-container${collapsed ? " is-navigation-collapsed" : ""}${navigationOpen ? " is-navigation-open" : ""}`}
    >
      <aside
        className="app-sidebar"
        onKeyDown={(event) => {
          if (event.key === "Escape" && navigationOpen) {
            setMenuLocation(null);
            mobileToggle.current?.focus();
          }
        }}
      >
        <div className="app-sidebar-header">
          <Link
            className="app-brand"
            to="/files-center"
            aria-label="Lunar Agent 首页"
            onClick={() => setMenuLocation(null)}
          >
            <AppstoreOutlined aria-hidden="true" />
            <span className="app-brand-name">Lunar Agent</span>
          </Link>
          <button
            ref={mobileToggle}
            type="button"
            className="app-mobile-navigation-toggle"
            aria-label={navigationOpen ? "关闭导航" : "打开导航"}
            aria-expanded={navigationOpen}
            aria-controls="platform-navigation"
            onClick={() => setMenuLocation(navigationOpen ? null : location.key)}
          >
            {navigationOpen ? <CloseOutlined /> : <MenuOutlined />}
          </button>
        </div>
        <nav id="platform-navigation" className="app-navigation" aria-label="工作台导航">
          {navigation.map((item) => (
            <Link
              key={item.to}
              to={item.to}
              className={`app-navigation-link${item.active ? " active" : ""}`}
              aria-label={item.label}
              aria-current={item.active ? "page" : undefined}
              title={item.label}
              onClick={() => setMenuLocation(null)}
            >
              <span className="app-navigation-icon" aria-hidden="true">
                {item.icon}
              </span>
              <span className="app-navigation-label">{item.label}</span>
            </Link>
          ))}
        </nav>
        <div className="app-sidebar-footer">
          <button
            type="button"
            className="app-navigation-collapse"
            aria-label={collapsed ? "展开导航" : "收起导航"}
            title={collapsed ? "展开导航" : "收起导航"}
            aria-expanded={!collapsed}
            aria-controls="platform-navigation"
            onClick={() => setCollapsed((value) => !value)}
          >
            <span className="app-navigation-icon" aria-hidden="true">
              {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            </span>
            <span className="app-navigation-label">收起导航</span>
          </button>
        </div>
      </aside>
      <div className="app-content">
        <Suspense fallback={<LoadingFallback />}>
          <Outlet />
        </Suspense>
      </div>
    </div>
  );
}

export default App;
