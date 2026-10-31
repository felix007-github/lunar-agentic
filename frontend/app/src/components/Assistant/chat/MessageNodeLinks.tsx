import { useState } from "react";
import type { AiEditNodeReference } from "@lpcp/html-editor/core";

export function MessageNodeLinks({ references, onReveal, disabled }: {
  references: AiEditNodeReference[];
  onReveal: (reference: AiEditNodeReference) => Promise<boolean>;
  disabled: boolean;
}) {
  const [notice, setNotice] = useState("");
  if (!references.length) return null;
  const reveal = async (reference: AiEditNodeReference) => {
    try {
      setNotice(await onReveal(reference) ? "" : "对应内容已变化或已删除，无法准确定位。");
    } catch {
      setNotice("编辑器暂时无法定位，请稍后重试。");
    }
  };
  const links = references.map((reference, index) => (
    <button type="button" key={`${reference.path.join(".")}-${index}`}
      disabled={disabled} title={disabled ? "请切换到 Rich 编辑模式后定位" : reference.label}
      onClick={() => void reveal(reference)}>
      <span aria-hidden="true">↗</span>
      <span>{references.length === 1 ? "定位到节点" : `位置 ${index + 1}`} · {reference.label}</span>
    </button>
  ));
  return <div className="ai-edit-assistant__node-links">
    {references.length === 1 ? links : <details>
      <summary>查看修改位置（{references.length}）</summary>
      {links}
    </details>}
    {notice ? <small role="status">{notice}</small> : null}
  </div>;
}
