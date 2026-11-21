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
import type { RefObject } from "react";
import { Link } from "react-router-dom";

type PlatformSidebarProps = Readonly<{
  pathname: string;
  collapsed: boolean;
  navigationOpen: boolean;
  mobileToggle: RefObject<HTMLButtonElement | null>;
  onCloseMenu: () => void;
  onToggleMenu: () => void;
  onToggleCollapsed: () => void;
}>;

export function PlatformSidebar({ pathname, collapsed, navigationOpen, mobileToggle, onCloseMenu, onToggleMenu, onToggleCollapsed }: PlatformSidebarProps) {
  const navigation = [
    {
      to: "/files-center",
      label: "文档工作台",
      icon: <FileTextOutlined />,
      active:
        pathname === "/files-center" ||
        pathname.startsWith("/human-loop/"),
    },
    {
      to: "/search",
      label: "法律搜索",
      icon: <SearchOutlined />,
      active: pathname === "/search",
    },
    {
      to: "/flows",
      label: "对话流程 · RSI",
      icon: <ApartmentOutlined />,
      active: pathname === "/flows",
    },
    {
      to: "/evaluations",
      label: "评测",
      icon: <ExperimentOutlined />,
      active: pathname === "/evaluations",
    },
  ];

  return (
    <aside
        className="app-sidebar"
        onKeyDown={(event) => {
          if (event.key === "Escape" && navigationOpen) {
            onCloseMenu();
            mobileToggle.current?.focus();
          }
        }}
      >
        <div className="app-sidebar-header">
          <Link
            className="app-brand"
            to="/files-center"
            aria-label="Lunar Agent 首页"
            onClick={() => onCloseMenu()}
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
            onClick={() => onToggleMenu()}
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
              onClick={() => onCloseMenu()}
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
            onClick={onToggleCollapsed}
          >
            <span className="app-navigation-icon" aria-hidden="true">
              {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
            </span>
            <span className="app-navigation-label">收起导航</span>
          </button>
        </div>
      </aside>
  );
}
