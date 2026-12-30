import { WtIcon } from "@mache-hangar/components/react";
import { useEffect, useState, type RefObject } from "react";
import { TeamOutlined } from "@ant-design/icons";
import { Link } from "react-router-dom";
import { AccountMenu } from "@/auth/AccountMenu";
import { AuthStatus } from "@/auth/AuthStatus";
import { canEditDocuments } from "@/auth/types";
import { useAuth } from "@/auth/useAuth";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { startRiskReminderStream } from "@/services/risk-reminder-stream";
import { subscribeRiskReminders } from "@/services/risk-reminders";
import { risksApi } from "@/services/risks-api";

type PlatformSidebarProps = Readonly<{
  pathname: string;
  collapsed: boolean;
  navigationOpen: boolean;
  mobileToggle: RefObject<HTMLButtonElement | null>;
  onCloseMenu: () => void;
  onToggleMenu: () => void;
  onToggleCollapsed: () => void;
}>;

function ExpiryReminders({ isAdmin }: Readonly<{ isAdmin: boolean }>) {
  const [reminders, setReminders] = useState<{ count: number; reassignCount?: number }>();
  useEffect(() => {
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    let loading = false;
    let refreshAgain = false;
    async function refresh() {
      if (signal.aborted) return;
      if (loading) {
        refreshAgain = true;
        return;
      }
      loading = true;
      try {
        const result = await risksApi.reminders(signal);
        if (!signal.aborted) setReminders(result.success ? result.data : undefined);
      } catch {
        if (!signal.aborted) setReminders(undefined);
      } finally {
        loading = false;
        if (refreshAgain) {
          refreshAgain = false;
          void refresh();
        }
      }
    }
    function refreshVisible() {
      if (!document.hidden) void refresh();
    }
    refreshVisible();
    const timer = window.setInterval(refreshVisible, 5 * 60_000);
    document.addEventListener("visibilitychange", refreshVisible);
    const unsubscribe = subscribeRiskReminders(refresh);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", refreshVisible);
      unsubscribe();
    };
  }, []);

  const personal = reminders?.count ?? 0;
  const reassign = isAdmin ? reminders?.reassignCount ?? 0 : 0;
  const count = personal + reassign;
  if (!count) return null;
  const description = [
    personal > 0 && `你负责的 ${personal} 份合同已到期或将在 7 天内到期`,
    reassign > 0 && `有 ${reassign} 份合同需改派`,
  ].filter(Boolean).join("，");
  return (
    <span className="app-navigation-reminders" role="status" title={description} aria-label={description}>
      {count > 99 ? "99+" : count}
    </span>
  );
}

export function PlatformSidebar({ pathname, collapsed, navigationOpen, mobileToggle, onCloseMenu, onToggleMenu, onToggleCollapsed }: PlatformSidebarProps) {
  const { phase, user, revalidate } = useAuth();
  const accountId = phase === "authenticated" ? user?.id : undefined;
  useEffect(() => {
    if (accountId) return startRiskReminderStream(revalidate);
  }, [accountId, revalidate]);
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
              {item.to === "/" && !item.active && accountId && canEditDocuments(user) && (
                <ExpiryReminders key={`${accountId}:${user?.role}`} isAdmin={user?.role === "admin"} />
              )}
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
