import { Alert, Input, Modal, type InputRef } from "antd";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { UiButton } from "@/components/common/UiButton";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { authApi } from "./auth-api";
import { isValidPasswordLength, MIN_PASSWORD_LENGTH, PASSWORD_INPUT_LIMIT, PASSWORD_LENGTH_ERROR } from "./password";
import type { AuthUser } from "./types";

export function UserAccountDialog({ account, onClose, onSaved }: Readonly<{
  account: AuthUser;
  onClose: () => void;
  onSaved: (updated: AuthUser, passwordChanged: boolean) => void;
}>) {
  const [name, setName] = useState(account.displayName);
  const [newPassword, setNewPassword] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<{ message: string; field?: "name" | "password" }>();
  const nameInput = useRef<InputRef>(null);
  const passwordInput = useRef<InputRef>(null);
  const lifetime = useRef<AbortController | null>(null);
  const inFlight = useRef(false);
  const displayName = name.trim();
  const nameChanged = displayName !== account.displayName;
  const passwordChanged = newPassword !== "";

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    return () => controller.abort();
  }, []);

  async function save() {
    const controller = lifetime.current;
    if (!controller || inFlight.current || (!nameChanged && !passwordChanged)) return;
    if (nameChanged && (!displayName || Array.from(displayName).length > 80)) {
      setError({ field: "name", message: "显示名称需为 1–80 个字符。" });
      nameInput.current?.focus();
      return;
    }
    if (passwordChanged && !isValidPasswordLength(newPassword)) {
      setError({ field: "password", message: PASSWORD_LENGTH_ERROR });
      passwordInput.current?.focus();
      return;
    }
    const signal = sessionRequestSignal(controller.signal);
    if (signal.aborted) return;

    inFlight.current = true;
    setSaving(true);
    setError(undefined);
    try {
      const { user } = await authApi.updateUser(account.id, {
        ...(nameChanged ? { displayName } : {}),
        ...(passwordChanged ? { newPassword } : {}),
      }, signal);
      if (!signal.aborted) onSaved(user, passwordChanged);
    } catch (failure) {
      if (!signal.aborted) {
        setError({ message: failure instanceof Error ? failure.message : "保存账号失败，请重试。" });
      }
    } finally {
      inFlight.current = false;
      if (!signal.aborted) setSaving(false);
    }
  }

  function handleEnter(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    event.preventDefault();
    void save();
  }

  const nameInvalid = error?.field === "name";
  const passwordInvalid = error?.field === "password";

  return <Modal open centered width={440} title="编辑账号" className="user-management-modal"
    closable={!saving} maskClosable={!saving} keyboard={!saving}
    onCancel={() => { if (!inFlight.current) onClose(); }}
    afterOpenChange={open => { if (open) nameInput.current?.focus({ cursor: "all" }); }}
    footer={<>
      <UiButton plain disabled={saving} onPress={onClose}>取消</UiButton>
      <UiButton id="auth-save-display-name" loading={saving} disabled={saving || (!nameChanged && !passwordChanged)}
        onPress={() => void save()}>保存</UiButton>
    </>}>
    <div className="user-account-form">
      <label htmlFor="edit-account-display-name">显示名称 <small>@{account.username}</small></label>
      <Input ref={nameInput} id="edit-account-display-name" value={name} disabled={saving}
        status={nameInvalid ? "error" : undefined} aria-invalid={nameInvalid}
        aria-describedby={nameInvalid ? "edit-account-error" : undefined}
        onChange={event => { setName(event.target.value); setError(undefined); }} onPressEnter={handleEnter} />
      <label htmlFor="edit-account-new-password">新密码 <small>选填</small></label>
      <Input.Password ref={passwordInput} id="edit-account-new-password" value={newPassword}
        autoComplete="new-password" minLength={MIN_PASSWORD_LENGTH} maxLength={PASSWORD_INPUT_LIMIT}
        placeholder="留空保留现有密码" disabled={saving}
        status={passwordInvalid ? "error" : undefined} aria-invalid={passwordInvalid}
        aria-describedby={passwordInvalid ? "edit-account-error" : undefined}
        onChange={event => { setNewPassword(event.target.value); setError(undefined); }} onPressEnter={handleEnter} />
      {error && <Alert id="edit-account-error" type="error" message={error.message} showIcon role="alert" />}
    </div>
  </Modal>;
}
