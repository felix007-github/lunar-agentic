import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Alert, ConfigProvider, Empty, Input, Modal, Pagination, Select, Table, Tag } from "antd";
import { CheckCircleOutlined, EditOutlined, PlusOutlined, ReloadOutlined, StopOutlined } from "@ant-design/icons";
import { UiButton } from "@/components/common/UiButton";
import { workspaceSurfaceTheme } from "@/assets/styles/workspace-theme";
import "@/assets/styles/pages/document-library.scss";
import "./user-management.scss";
import { authApi } from "./auth-api";
import type { AuthUser, UserRole } from "./types";
import { useAuth } from "./useAuth";
import { UserDisplayNameDialog } from "./UserDisplayNameDialog";

export default function UserManagementPage() {
  return <UserManagementContent />;
}

function UserManagementContent() {
  const { user, revalidate } = useAuth();
  const isAdmin = user?.role === "admin";
  const [items, setItems] = useState<AuthUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [pendingId, setPendingId] = useState<string>();
  const [role, setRole] = useState<UserRole>("member");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [creating, setCreating] = useState(false);
  const [editingAccount, setEditingAccount] = useState<AuthUser>();
  const [createError, setCreateError] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const form = useRef<HTMLFormElement>(null);
  const loadController = useRef<AbortController | null>(null);

  const load = useCallback(() => {
    loadController.current?.abort();
    const controller = new AbortController();
    loadController.current = controller;
    return authApi.users(controller.signal).then(({ items: users }) => {
      if (!controller.signal.aborted) {
        setItems(users);
        setError("");
      }
    }).catch(failure => {
      if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "用户列表加载失败。");
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
  }, []);

  function reload() {
    setLoading(true);
    setError("");
    void load();
  }

  useEffect(() => {
    void load();
    return () => loadController.current?.abort();
  }, [load]);

  async function createUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isAdmin || saving) return;
    const values = new FormData(event.currentTarget);
    const username = String(values.get("username") ?? "").trim();
    const displayName = String(values.get("displayName") ?? "").trim();
    const password = String(values.get("password") ?? "");
    setSaving(true);
    setCreateError("");
    setSuccess("");
    try {
      const created = await authApi.createUser({ username, password, role, ...(displayName ? { displayName } : {}) });
      setItems(previous => [created.user, ...previous]);
      form.current?.reset();
      setRole("member");
      setCreating(false);
      setPage(1);
      setSuccess("账号已创建，用户可使用设置的用户名和密码登录。");
    } catch (failure) {
      setCreateError(failure instanceof Error ? failure.message : "创建账号失败。");
    } finally {
      setSaving(false);
    }
  }

  async function setActive(account: AuthUser, active: boolean) {
    if (!isAdmin) return;
    setPendingId(account.id);
    setError("");
    setSuccess("");
    try {
      const updated = await authApi.updateUser(account.id, { active });
      setItems(previous => previous.map(item => item.id === updated.user.id ? updated.user : item));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "更新账号失败。");
      throw failure;
    } finally {
      setPendingId(undefined);
    }
  }

  function toggleAccount(account: AuthUser) {
    if (!isAdmin) return;
    if (!account.active) {
      void setActive(account, true).catch(() => undefined);
      return;
    }
    Modal.confirm({
      title: "停用此账号？",
      content: <>停用后，{account.displayName} 将被退出登录。该账号的个人资料会保留。</>,
      okText: "停用账号",
      cancelText: "取消",
      okButtonProps: { danger: true },
      onOk: () => setActive(account, false),
    });
  }

  function displayNameSaved(updated: AuthUser) {
    setItems(previous => previous.map(account => account.id === updated.id ? updated : account));
    setEditingAccount(undefined);
    setError("");
    setSuccess("显示名称已更新。");
    if (updated.id === user?.id) void revalidate();
  }

  return (
    <ConfigProvider theme={workspaceSurfaceTheme}>
      <div className="files-center-container user-management-page flex">
        <div className="right-side">
          <header className="workspace-header top-header">
            <div className="library-page-heading"><p>ACCOUNT MANAGEMENT</p><h1 className="header-title">Users</h1></div>
            <div className="library-header-actions">
              {isAdmin && <UiButton onPress={() => { setCreateError(""); setRole("member"); setCreating(true); }}><PlusOutlined slot="before" />新建账号</UiButton>}
              <UiButton plain disabled={loading} loading={loading} onPress={reload}><ReloadOutlined slot="before" />刷新</UiButton>
            </div>
          </header>
          <div className="content">
            <div className="table-area">
              {error && <Alert className="library-feedback" type="error" message={error} showIcon role="alert" />}
              {success && <Alert className="library-feedback" type="success" message={success} showIcon />}
              <Table<AuthUser> rowKey="id" dataSource={items.slice((page - 1) * pageSize, page * pageSize)} loading={loading} pagination={false} scroll={{ x: 800 }}
                rowClassName={(_, index) => index % 2 === 1 ? "table-row-even" : ""}
                locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无账号" /> }} columns={[
                  { title: "用户名", dataIndex: "username", width: 180, render: (value: string, account) => <span>{value}{account.id === user?.id && <Tag className="current-account-tag">当前账号</Tag>}</span> },
                  { title: "显示名称", dataIndex: "displayName", ellipsis: true },
                  { title: "角色", dataIndex: "role", width: 120, render: (value: UserRole) => <Tag color={value === "admin" ? "green" : "default"}>{value === "admin" ? "管理员" : "普通用户"}</Tag> },
                  { title: "状态", dataIndex: "active", width: 100, render: (active: boolean) => <Tag color={active ? "success" : "default"}>{active ? "正常" : "已停用"}</Tag> },
                  { title: "创建时间", dataIndex: "createdAt", width: 180, render: (value: string) => <span className="library-record-date">{new Date(value).toLocaleString("zh-CN", { hour12: false })}</span> },
                  {
                    title: "操作", width: 108, hidden: !isAdmin,
                    render: (_, account) => {
                      const statusLabel = account.active ? "停用账号" : "启用账号";
                      const StatusIcon = account.active ? StopOutlined : CheckCircleOutlined;
                      return <div className="user-management-actions">
                        <UiButton plain className="library-icon-action" aria-label="编辑显示名称" title="编辑显示名称"
                          disabled={loading || pendingId !== undefined} onPress={() => setEditingAccount(account)}>
                          <EditOutlined slot="before" aria-hidden="true" />
                        </UiButton>
                        <UiButton plain className="library-icon-action" aria-label={statusLabel} title={statusLabel}
                          disabled={account.id === user?.id || pendingId !== undefined}
                          loading={pendingId === account.id} onPress={() => toggleAccount(account)}>
                          <StatusIcon slot="before" aria-hidden="true" />
                        </UiButton>
                      </div>;
                    },
                  },
                ]} />
            </div>
            <div className="pagination-container flex col-center row-center">
              <Pagination total={items.length} current={page} pageSize={pageSize} showTotal={value => "Total " + value} showSizeChanger showQuickJumper onChange={(next, size) => { setPage(next); setPageSize(size); }} />
            </div>
          </div>
        </div>
      </div>
      {isAdmin && editingAccount && <UserDisplayNameDialog account={editingAccount}
        onClose={() => setEditingAccount(undefined)} onSaved={displayNameSaved} />}
      <Modal className="user-management-modal" title="新建账号" open={isAdmin && creating} destroyOnClose footer={null}
        closable={!saving} maskClosable={!saving} keyboard={!saving} onCancel={() => { if (!saving) setCreating(false); }}>
        <p className="user-management-intro">每个账号拥有独立的文档、会话和标注数据。</p>
        {createError && <Alert type="error" message={createError} showIcon role="alert" />}
        <form className="user-management-form" ref={form} onSubmit={createUser}>
          <label htmlFor="new-account-username">用户名</label>
          <Input id="new-account-username" name="username" autoComplete="off" required minLength={3} maxLength={32} pattern="[A-Za-z][A-Za-z0-9._-]{2,31}" title="3–32 个字符，以英文字母开头，可使用字母、数字、点、下划线和短横线。" disabled={saving} />
          <label htmlFor="new-account-display-name">显示名称 <span>选填</span></label>
          <Input id="new-account-display-name" name="displayName" autoComplete="off" maxLength={80} disabled={saving} />
          <label htmlFor="new-account-password">初始密码</label>
          <Input.Password id="new-account-password" name="password" autoComplete="new-password" required minLength={10} maxLength={128} placeholder="至少 10 个字符" disabled={saving} />
          <label htmlFor="new-account-role">角色</label>
          <Select id="new-account-role" value={role} onChange={setRole} disabled={saving} options={[{ value: "member", label: "普通用户" }, { value: "admin", label: "管理员" }]} />
          <UiButton id="auth-create-user" className="user-management-create" loading={saving} disabled={saving} onPress={() => form.current?.requestSubmit()}>创建账号</UiButton>
          <button type="submit" hidden tabIndex={-1} aria-hidden="true" />
        </form>
      </Modal>
    </ConfigProvider>
  );
}
