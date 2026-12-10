import { Alert, Input, Modal, type InputRef } from "antd";
import { useEffect, useRef, useState } from "react";
import { UiButton } from "@/components/common/UiButton";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { authApi } from "./auth-api";
import type { AuthUser } from "./types";

export function UserDisplayNameDialog({ account, onClose, onSaved }: Readonly<{
  account: AuthUser;
  onClose: () => void;
  onSaved: (updated: AuthUser) => void;
}>) {
  const [name, setName] = useState(account.displayName);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const input = useRef<InputRef>(null);
  const lifetime = useRef<AbortController | null>(null);
  const inFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    return () => controller.abort();
  }, []);

  async function save() {
    const controller = lifetime.current;
    const displayName = name.trim();
    if (!controller || inFlight.current || displayName === account.displayName) return;
    if (!displayName || Array.from(displayName).length > 80) {
      setError("显示名称需为 1–80 个字符。");
      input.current?.focus();
      return;
    }
    const signal = sessionRequestSignal(controller.signal);
    if (signal.aborted) return;

    inFlight.current = true;
    setSaving(true);
    setError("");
    try {
      const { user } = await authApi.updateUser(account.id, { displayName }, signal);
      if (!signal.aborted) onSaved(user);
    } catch (failure) {
      if (!signal.aborted) setError(failure instanceof Error ? failure.message : "保存显示名称失败，请重试。");
    } finally {
      inFlight.current = false;
      if (!signal.aborted) setSaving(false);
    }
  }

  return <Modal open centered width={440} title="编辑显示名称" className="user-management-modal"
    closable={!saving} maskClosable={!saving} keyboard={!saving}
    onCancel={() => { if (!inFlight.current) onClose(); }}
    afterOpenChange={open => { if (open) input.current?.focus({ cursor: "all" }); }}
    footer={<>
      <UiButton plain disabled={saving} onPress={onClose}>取消</UiButton>
      <UiButton id="auth-save-display-name" loading={saving} disabled={saving || name.trim() === account.displayName}
        onPress={() => void save()}>保存</UiButton>
    </>}>
    <div className="user-display-name-form">
      <label htmlFor="edit-account-display-name">显示名称 <small>@{account.username}</small></label>
      <Input ref={input} id="edit-account-display-name" value={name} disabled={saving}
        status={error ? "error" : undefined} aria-invalid={Boolean(error)}
        aria-describedby={error ? "edit-account-display-name-error" : undefined}
        onChange={event => { setName(event.target.value); setError(""); }}
        onPressEnter={event => { if (!event.nativeEvent.isComposing) { event.preventDefault(); void save(); } }} />
      {error && <Alert id="edit-account-display-name-error" type="error" message={error} showIcon role="alert" />}
    </div>
  </Modal>;
}
