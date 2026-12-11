import { Alert, Modal, Space, Tag, Typography } from "antd";
import { UiButton } from "../common/UiButton";

type NoticeProps = Readonly<{
  conflict: boolean;
  draftError?: string;
  recovery?: { updatedAt: number; baseVersion: string };
  version: string;
  busy: boolean;
  canRestore?: boolean;
  onRestore: () => void;
  onDiscard: () => void;
  onReload: () => void;
  onDownload: () => void;
}>;

export function DocumentPersistenceNotice({ conflict, draftError, recovery, version, busy, canRestore = true,
  onRestore, onDiscard, onReload, onDownload }: NoticeProps) {
  if (!recovery && !conflict && !draftError) return null;
  return <Space direction="vertical" size={8} style={{ width: "100%", flexShrink: 0, maxHeight: "35vh", overflowY: "auto" }}>
    {recovery && <Alert showIcon type="info" message="发现未保存的本机草稿"
      description={`草稿时间：${new Date(recovery.updatedAt).toLocaleString()}。${
        recovery.baseVersion !== version ? "服务器已有更新，恢复后仍需处理版本冲突。" : "恢复后可继续编辑并保存。"}`}
      action={<Space wrap>
        <UiButton disabled={busy || !canRestore} onPress={onRestore}>恢复草稿</UiButton>
        <UiButton plain disabled={busy} onPress={onDiscard}>放弃草稿</UiButton>
      </Space>} />}
    {conflict && <Alert showIcon type="warning" message="文档版本冲突，尚未覆盖服务器内容"
      description="其他窗口或用户已保存更新。请先下载当前修改留存，再加载最新版本并合并需要保留的内容。"
      action={<Space wrap>
        <UiButton plain disabled={busy} onPress={onDownload}>下载当前修改</UiButton>
        <UiButton disabled={busy} onPress={onReload}>加载最新版本</UiButton>
      </Space>} />}
    {draftError && <Alert showIcon type="warning" message="本机草稿保存失败"
      description={`${draftError} 请及时保存到服务器，或下载当前修改。`}
      action={<UiButton plain disabled={busy} onPress={onDownload}>下载当前修改</UiButton>} />}
  </Space>;
}

export function DocumentSaveStatus({ dirty, saving, conflict }: Readonly<{
  dirty: boolean; saving: boolean; conflict: boolean;
}>) {
  return <span role="status" aria-label="文档保存状态">
    <Tag bordered={false} color={conflict ? "warning" : dirty ? "processing" : "default"}>
      {saving ? "保存中…" : conflict ? "版本冲突" : dirty ? "未保存" : "已保存"}
    </Tag>
  </span>;
}

export function DocumentLeaveDialog({ open, saving, canSave, pendingPreview, draftError, exportBlocked,
  onCancel, onLeave, onSaveAndLeave }: Readonly<{
  open: boolean; saving: boolean; canSave: boolean; pendingPreview: boolean; draftError?: string; exportBlocked: boolean;
  onCancel: () => void; onLeave: () => void; onSaveAndLeave: () => void;
}>) {
  return <Modal open={open} centered title="离开前保存修改？" closable={!saving}
    maskClosable={false} onCancel={onCancel} destroyOnHidden
    footer={<Space wrap>
      <UiButton plain disabled={saving} onPress={onCancel}>继续编辑</UiButton>
      <UiButton plain disabled={saving} onPress={onLeave}>直接离开</UiButton>
      <UiButton disabled={!canSave || saving || pendingPreview} loading={saving} onPress={onSaveAndLeave}>保存后离开</UiButton>
    </Space>}>
    <Typography.Paragraph>当前内容尚未全部保存到服务器。</Typography.Paragraph>
    <Typography.Paragraph type={draftError ? "danger" : "secondary"}>
      {draftError ? "本机草稿保存失败，直接离开可能丢失修改。请先保存或下载当前修改。" : "可恢复的正文修改会保留为当前账号的本机草稿。"}
      {pendingPreview && " 尚未接受的 AI 修改建议不会保存在草稿中。"}
      {exportBlocked && " 部分修改暂时无法导出，草稿只包含上次可导出的正文。"}
    </Typography.Paragraph>
  </Modal>;
}
