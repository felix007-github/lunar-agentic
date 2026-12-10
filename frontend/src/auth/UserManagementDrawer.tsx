import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Alert, Drawer, Empty, Input, Modal, Select, Table, Tag } from "antd";
import { UiButton } from "@/components/common/UiButton";
import { authApi } from "./auth-api";
import type { AuthUser, UserRole } from "./types";
import { useAuth } from "./useAuth";

type Props = Readonly<{ open: boolean; onClose: () => void }>;

export function UserManagementDrawer({ open, onClose }: Props) {
  const { user } = useAuth();
  const [items, setItems] = useState<AuthUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [pendingId, setPendingId] = useState<string>();
  const [role, setRole] = useState<UserRole>("member");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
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
    if (!open) return;
    void load();
    return () => loadController.current?.abort();
  }, [load, open]);

  async function createUser(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const values = new FormData(event.currentTarget);
    const username = String(values.get("username") ?? "").trim();
    const displayName = String(values.get("displayName") ?? "").trim();
    const password = String(values.get("password") ?? "");
    setSaving(true);
    setError("");
    setSuccess("");
    try {
      const created = await authApi.createUser({ username, password, role, ...(displayName ? { displayName } : {}) });
      setItems(previous => [created.user, ...previous]);
      form.current?.reset();
      setRole("member");
      setSuccess("账号已创建，用户可使用设置的用户名和密码登录。");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "创建账号失败。");
    } finally {
      setSaving(false);
    }
  }

  async function setActive(account: AuthUser, active: boolean) {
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

  return (
    <Drawer className="user-management-drawer" title="用户管理" width={680} open={open} onClose={onClose} destroyOnClose extra={<UiButton plain disabled={loading} onPress={reload}>刷新</UiButton>}>
      <p className="user-management-intro">管理账号访问权限。每个账号拥有独立的文档、会话和标注数据。</p>
      {error && <Alert type="error" message={error} showIcon role="alert" />}
      {success && <Alert type="success" message={success} showIcon />}
      <section className="user-management-section" aria-labelledby="create-account-title">
        <h3 id="create-account-title">新建账号</h3>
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
      </section>
      <section className="user-management-section" aria-labelledby="account-list-title">
        <h3 id="account-list-title">全部账号 <span>{items.length}</span></h3>
        <Table<AuthUser> size="small" rowKey="id" dataSource={items} loading={loading} pagination={false} scroll={{ x: 510 }} locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无账号" /> }} columns={[
          { title: "用户", dataIndex: "displayName", render: (_, account) => <span className="account-list-name">{account.displayName}<small>@{account.username}{account.id === user?.id ? " · 当前账号" : ""}</small></span> },
          { title: "角色", dataIndex: "role", width: 92, render: (value: UserRole) => <Tag color={value === "admin" ? "green" : "default"}>{value === "admin" ? "管理员" : "普通用户"}</Tag> },
          { title: "状态", dataIndex: "active", width: 74, render: (active: boolean) => <Tag>{active ? "正常" : "已停用"}</Tag> },
          { title: "操作", width: 80, render: (_, account) => <UiButton size="min" plain disabled={account.id === user?.id || pendingId !== undefined} loading={pendingId === account.id} onPress={() => toggleAccount(account)}>{account.active ? "停用" : "启用"}</UiButton> },
        ]} />
      </section>
    </Drawer>
  );
}
