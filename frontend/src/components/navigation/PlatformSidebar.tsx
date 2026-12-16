import { WtIcon } from "@mache-hangar/components/react";
import type { RefObject } from "react";
import { TeamOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";
import { AccountMenu } from "@/auth/AccountMenu";
import { AuthStatus } from "@/auth/AuthStatus";
import { useAuth } from "@/auth/useAuth";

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
  const { phase, user } = useAuth();
  const accountId = phase === "authenticated" ? user?.id : undefined;
  const collapseLabel = collapsed ? "Expand sidebar" : "Collapse sidebar";
  const navigation = [
    {
      to: "/",
      label: "Dashboard",
      icon: "dashboard",
      active: pathname === "/",
    },
    {
      to: "/assistant",
      label: "Assistant",
      icon: "tips",
      active: pathname === "/assistant",
    },
    {
      to: "/files-center",
      label: "Data Bank",
      icon: "article",
      active: pathname === "/files-center",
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
            to="/"
            aria-label="Lunar Agent 首页"
            onClick={() => onCloseMenu()}
          >
            <WtIcon name="dashboard" size="22px" aria-hidden="true" />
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
            <WtIcon name={navigationOpen ? "clear" : "burgermenu"} size="18px" aria-hidden="true" />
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
                <WtIcon name={item.icon} size="18px" />
              </span>
              <span className="app-navigation-label">{item.label}</span>
            </Link>
          ))}
          {accountId && (
            <Link
              id="auth-manage-users"
              to="/users"
              className={`app-navigation-link${pathname === "/users" ? " active" : ""}`}
              aria-label="Users"
              aria-current={pathname === "/users" ? "page" : undefined}
              title="Users"
              onClick={() => {
                onCloseMenu();
              }}
            >
              <span className="app-navigation-icon" aria-hidden="true"><TeamOutlined /></span>
              <span className="app-navigation-label">Users</span>
            </Link>
          )}
        </nav>
        <div className="app-sidebar-account">
          {accountId ? <AccountMenu key={accountId} /> : <AuthStatus placement="account" />}
        </div>
        <div className="app-sidebar-footer">
          <button
            type="button"
            className="app-navigation-collapse"
            aria-label={collapseLabel}
            title={collapseLabel}
            aria-expanded={!collapsed}
            aria-controls="platform-navigation"
            onClick={onToggleCollapsed}
          >
            <span className="app-navigation-icon" aria-hidden="true">
              <WtIcon name={collapsed ? "left_panel_open" : "left_panel_close"} size="18px" />
            </span>
            <span className="app-navigation-label">{collapseLabel}</span>
          </button>
        </div>
      </aside>
  );
}
