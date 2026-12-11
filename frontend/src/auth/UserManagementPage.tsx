import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Alert, ConfigProvider, Empty, Input, Modal, Pagination, Select, Table, Tag } from "antd";
import { CheckCircleOutlined, EditOutlined, PlusOutlined, ReloadOutlined, StopOutlined } from "@ant-design/icons";
import { UiButton } from "@/components/common/UiButton";
import { workspaceSurfaceTheme } from "@/assets/styles/workspace-theme";
import { notify } from "@/utils/notifications";
import "@/assets/styles/pages/document-library.scss";
import "./user-management.scss";
import { authApi } from "./auth-api";
import { isValidPasswordLength, MIN_PASSWORD_LENGTH, PASSWORD_INPUT_LIMIT, PASSWORD_LENGTH_ERROR } from "./password";
import { canEditDocuments, type AuthUser, type DocumentPermission, type UserRole } from "./types";
import { useAuth } from "./useAuth";
import { UserAccountDialog } from "./UserAccountDialog";

const documentPermissions: { value: DocumentPermission; label: string }[] = [
  { value: "read", label: "只读" },
  { value: "edit", label: "可编辑" },
];

export default function UserManagementPage() {
  return <UserManagementContent />;
}

function UserManagementContent() {
  const { user, revalidate } = useAuth();
  const isAdmin = user?.role === "admin";
  const [items, setItems] = useState<AuthUser[]>([]);
  const outdatedPermissionApi = isAdmin && items.some(account =>
    account.role === "member" && account.documentPermission === undefined);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [pendingId, setPendingId] = useState<string>();
  const [permissionUpdateId, setPermissionUpdateId] = useState<string>();
  const userUpdatePending = pendingId !== undefined || permissionUpdateId !== undefined;
  const [role, setRole] = useState<UserRole>("member");
  const [error, setError] = useState("");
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
    if (!isValidPasswordLength(password)) {
      setCreateError(PASSWORD_LENGTH_ERROR);
      return;
    }
    setSaving(true);
    setCreateError("");
    try {
      const created = await authApi.createUser({ username, password, role, ...(displayName ? { displayName } : {}) });
      setItems(previous => [created.user, ...previous]);
      form.current?.reset();
      setRole("member");
      setCreating(false);
      setPage(1);
      notify.success("账号已创建，用户可使用设置的用户名和密码登录。");
    } catch (failure) {
      setCreateError(failure instanceof Error ? failure.message : "创建账号失败。");
    } finally {
      setSaving(false);
    }
  }

  async function setActive(account: AuthUser, active: boolean) {
    if (!isAdmin || userUpdatePending) return;
    setPendingId(account.id);
    setError("");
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

  async function setDocumentPermission(account: AuthUser, permission: DocumentPermission) {
    if (!isAdmin || account.role !== "member" || account.documentPermission === undefined ||
      account.id === user?.id || userUpdatePending || loading) return;
    setPermissionUpdateId(account.id);
    setError("");
    try {
      const { user: updated } = await authApi.updateUser(account.id, { documentPermission: permission });
      setItems(previous => previous.map(item => item.id === updated.id ? updated : item));
      notify.success("文档权限已更新。");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "文档权限更新失败。");
    } finally {
      setPermissionUpdateId(undefined);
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

  function accountSaved(updated: AuthUser, passwordChanged: boolean) {
    setItems(previous => previous.map(account => account.id === updated.id ? updated : account));
    setEditingAccount(undefined);
    setError("");
    notify.success(passwordChanged ? "账号已更新，密码已重设。" : "显示名称已更新。");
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
              <UiButton plain disabled={loading || userUpdatePending} loading={loading} onPress={reload}><ReloadOutlined slot="before" />刷新</UiButton>
            </div>
          </header>
          <div className="content">
            <div className="table-area">
              {outdatedPermissionApi && <Alert className="library-feedback" type="warning" showIcon
                message="当前 Lunar API 使用旧版用户管理接口。请重启服务后刷新页面，再设置文档权限。" />}
              {error && <Alert className="library-feedback" type="error" message={error} showIcon role="alert" />}
              <Table<AuthUser> rowKey="id" dataSource={items.slice((page - 1) * pageSize, page * pageSize)} loading={loading} pagination={false} scroll={{ x: isAdmin ? 930 : 820 }}
                rowClassName={(_, index) => index % 2 === 1 ? "table-row-even" : ""}
                locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无账号" /> }} columns={[
                  { title: "用户名", dataIndex: "username", width: 180, render: (value: string, account) => <span>{value}{account.id === user?.id && <Tag className="current-account-tag">当前账号</Tag>}</span> },
                  { title: "显示名称", dataIndex: "displayName", ellipsis: true },
                  { title: "角色", dataIndex: "role", width: 120, render: (value: UserRole) => <Tag color={value === "admin" ? "green" : "default"}>{value === "admin" ? "管理员" : "普通用户"}</Tag> },
                  {
                    title: "文档权限", width: 126,
                    render: (_, account) => {
                      const editable = canEditDocuments(account);
                      if (account.role === "member" && account.documentPermission === undefined) {
                        return <Tag>待更新</Tag>;
                      }
                      if (!isAdmin || account.role !== "member" || account.id === user?.id) {
                        return <Tag color={editable ? "green" : "default"}>{editable ? "可编辑" : "只读"}</Tag>;
                      }
                      return (
                        <Select<DocumentPermission>
                          aria-label={`${account.username} 的文档权限`}
                          className="user-document-permission-select"
                          size="small"
                          value={editable ? "edit" : "read"}
                          options={documentPermissions}
                          disabled={loading || userUpdatePending}
                          loading={permissionUpdateId === account.id}
                          onChange={permission => void setDocumentPermission(account, permission)}
                        />
                      );
                    },
                  },
                  { title: "状态", dataIndex: "active", width: 100, render: (active: boolean) => <Tag color={active ? "success" : "default"}>{active ? "正常" : "已停用"}</Tag> },
                  { title: "创建时间", dataIndex: "createdAt", width: 180, render: (value: string) => <span className="library-record-date">{new Date(value).toLocaleString("zh-CN", { hour12: false })}</span> },
                  {
                    title: "操作", width: 108, hidden: !isAdmin,
                    render: (_, account) => {
                      const statusLabel = account.active ? "停用账号" : "启用账号";
                      const StatusIcon = account.active ? StopOutlined : CheckCircleOutlined;
                      return <div className="user-management-actions">
                        <UiButton plain className="library-icon-action" aria-label="编辑账号" title="编辑账号"
                          disabled={loading || userUpdatePending} onPress={() => setEditingAccount(account)}>
                          <EditOutlined slot="before" aria-hidden="true" />
                        </UiButton>
                        <UiButton plain className="library-icon-action" aria-label={statusLabel} title={statusLabel}
                          disabled={account.id === user?.id || userUpdatePending}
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
      {isAdmin && editingAccount && <UserAccountDialog account={editingAccount}
        onClose={() => setEditingAccount(undefined)} onSaved={accountSaved} />}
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
          <Input.Password id="new-account-password" name="password" autoComplete="new-password" required
            minLength={MIN_PASSWORD_LENGTH} maxLength={PASSWORD_INPUT_LIMIT} placeholder="至少 6 个字符" disabled={saving} />
          <label htmlFor="new-account-role">角色</label>
          <Select id="new-account-role" value={role} onChange={setRole} disabled={saving} options={[{ value: "member", label: "普通用户" }, { value: "admin", label: "管理员" }]} />
          <UiButton id="auth-create-user" className="user-management-create" loading={saving} disabled={saving} onPress={() => form.current?.requestSubmit()}>创建账号</UiButton>
          <button type="submit" hidden tabIndex={-1} aria-hidden="true" />
        </form>
      </Modal>
    </ConfigProvider>
  );
}
