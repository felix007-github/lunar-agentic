import { useState } from "react";
import { Avatar, Button, Dropdown, Modal } from "antd";
import { LogoutOutlined, TeamOutlined } from "@ant-design/icons";
import { UserManagementDrawer } from "./UserManagementDrawer";
import { useAuth } from "./useAuth";

export function AccountMenu() {
  const { user, logout } = useAuth();
  const [managing, setManaging] = useState(false);
  const [leaving, setLeaving] = useState(false);
  if (!user) return null;

  async function signOut() {
    if (leaving) return;
    setLeaving(true);
    try {
      await logout();
    } catch (error) {
      Modal.error({ title: "退出登录失败", content: error instanceof Error ? error.message : "请稍后重试。", okText: "知道了" });
    } finally {
      setLeaving(false);
    }
  }

  return <>
    <Dropdown trigger={["click"]} placement="topLeft" menu={{
      items: [
        { key: "identity", label: <span className="account-menu-summary">{user.displayName}<small>@{user.username}</small></span>, disabled: true },
        { type: "divider" },
        ...(user.role === "admin" ? [{ key: "users", icon: <TeamOutlined />, label: <span id="auth-manage-users">用户管理</span> }] : []),
        { key: "logout", icon: <LogoutOutlined />, label: <span id="auth-logout">退出登录</span>, danger: true, disabled: leaving },
      ],
      onClick: ({ key }) => { if (key === "users") setManaging(true); if (key === "logout") void signOut(); },
    }}>
      <Button id="account-menu-button" className="account-menu-trigger" type="text" aria-label="账号菜单" title={`${user.displayName}（${user.role === "admin" ? "管理员" : "普通用户"}）`} loading={leaving}>
        <Avatar size={28}>{Array.from(user.displayName || user.username)[0]?.toUpperCase()}</Avatar>
        <span className="account-menu-identity">{user.displayName}<small>{user.role === "admin" ? "管理员" : "个人空间"}</small></span>
      </Button>
    </Dropdown>
    {user.role === "admin" && managing && <UserManagementDrawer open onClose={() => setManaging(false)} />}
  </>;
}
