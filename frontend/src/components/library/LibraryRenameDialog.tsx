import { EditOutlined } from "@ant-design/icons";
import { Alert, Input, Modal, type InputRef } from "antd";
import { useEffect, useRef, useState } from "react";
import { UiButton } from "@/components/common/UiButton";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { libraryApi } from "@/services/library-api";
import type { LibraryItem } from "@/types/library";

export function LibraryRenameDialog({ item, onClose, onRenamed }: Readonly<{
  item: LibraryItem;
  onClose: () => void;
  onRenamed: (item: LibraryItem) => void;
}>) {
  const [title, setTitle] = useState(item.title || item.filename);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const input = useRef<InputRef>(null);
  const inFlight = useRef(false);
  const lifetime = useRef<AbortController | null>(null);
  const canRename = item.canRename === true;
  const shownError = canRename ? error : "你没有重命名此资料的权限。";

  useEffect(() => {
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    lifetime.current = controller;
    signal.addEventListener("abort", onClose, { once: true });
    return () => { signal.removeEventListener("abort", onClose); controller.abort(); };
  }, [onClose]);

  async function save() {
    const controller = lifetime.current;
    if (!canRename || inFlight.current || !controller || controller.signal.aborted) return;
    const name = title.trim();
    if (!name) { setError("请输入资料名称。"); input.current?.focus(); return; }
    if (Array.from(name).length > 180) { setError("资料名称不能超过 180 个字符。"); return; }
    const forbidden = Array.from(name).some(character => {
      const code = character.charCodeAt(0);
      return code < 32 || (code >= 127 && code <= 159) || character === "/" || character === "\\";
    });
    if (forbidden) { setError("名称不能包含控制字符、斜杠或反斜杠。"); return; }
    const signal = sessionRequestSignal(controller.signal);
    if (signal.aborted) return;
    inFlight.current = true;
    setPending(true);
    setError("");
    try {
      const result = await libraryApi.rename(item.id, name, signal);
      if (signal.aborted) return;
      if (!result.success || !result.data) { setError(result.message || "重命名失败，请重试。"); return; }
      onRenamed(result.data.item);
    } catch (failure) {
      if (!signal.aborted) setError(failure instanceof Error ? failure.message : "重命名失败，请重试。");
    } finally {
      inFlight.current = false;
      if (!signal.aborted) setPending(false);
    }
  }

  return <Modal open centered width={480} className="library-upload-modal library-rename-modal"
    title={<span className="library-rename-title"><EditOutlined aria-hidden="true" />重命名资料</span>}
    closable={!pending} maskClosable={!pending} keyboard={!pending}
    onCancel={() => { if (!inFlight.current) onClose(); }}
    afterOpenChange={shown => { if (shown) input.current?.focus({ cursor: "all", preventScroll: true }); }}
    footer={<div className="button-stack">
      <UiButton plain disabled={pending} onPress={onClose}>取消</UiButton>
      <UiButton loading={pending} disabled={pending || !canRename} onPress={() => void save()}>保存名称</UiButton>
    </div>}>
    <p className="library-rename-description">设置一个容易识别的名称，方便查找。原始文件、文档类型和上传者保持不变。</p>
    <label className="library-rename-label" htmlFor="library-rename-title">资料名称</label>
    <Input ref={input} id="library-rename-title" value={title} maxLength={180} showCount size="large"
      autoFocus disabled={pending || !canRename} status={shownError ? "error" : undefined} aria-invalid={Boolean(shownError)}
      aria-describedby={shownError ? "library-rename-error" : undefined} placeholder="请输入资料名称"
      onChange={event => { setTitle(event.target.value); setError(""); }}
      onPressEnter={event => { if (!event.nativeEvent.isComposing) { event.preventDefault(); void save(); } }} />
    {shownError && <Alert id="library-rename-error" className="library-rename-error" type="error" showIcon message={shownError} role="alert" />}
  </Modal>;
}
