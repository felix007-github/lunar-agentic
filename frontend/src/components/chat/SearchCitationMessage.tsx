import { useState } from "react";
import { Drawer } from "antd";
import { useCitationTask } from "../../hooks/useCitationTask";
import { citationsApi } from "../../services/citations-api";
import { CitationPreview } from "../citations/CitationPreview";
import { UiButton } from "../common/UiButton";
import "../../assets/styles/pages/citations.css";

function downloadHtml(id: string, filename: string) {
  const link = window.document.createElement("a");
  link.href = citationsApi.exportUrl(id);
  link.download = filename.replace(/\.html?$/i, "") + "-citations.html";
  link.hidden = true;
  window.document.body.appendChild(link);
  try {
    link.click();
  } finally {
    link.remove();
  }
}

export function SearchCitationMessage({
  id,
  filename,
  uploading,
  viewing,
  onView,
  onClose,
}: {
  id: string;
  filename: string;
  uploading: boolean;
  viewing: boolean;
  onView: (id: string) => void;
  onClose: () => void;
}) {
  const task = useCitationTask(id, uploading);
  const [selected, setSelected] = useState<string>();
  const document = task.document;
  const completed = document?.analysisStatus === "completed";
  const summary = completed
    ? document.counts.accepted
      ? `已生成 ${document.counts.accepted} 处引用标注。`
      : "未发现新的引用，文件可直接查看或下载。"
    : document?.analysisMessage || "正在读取文件…";
  const download = (
    <UiButton
      data-download-citations
      onPress={() => downloadHtml(id, filename)}
      disabled={!completed}
    >
      下载 HTML
    </UiButton>
  );
  return (
    <article
      className="message assistant citation-message"
      data-citation-document={id}
    >
      <div className="avatar" aria-hidden="true">
        ↻
      </div>
      <div className="message-main">
        <div className="message-meta">
          <strong>Loop</strong>
          <span>HTML 引用标注</span>
        </div>
        <section
          className="citations-workspace citation-chat-workspace"
          aria-label={filename + " 引用结果"}
        >
          <strong className="citation-chat-filename">{filename}</strong>
          <p className="citation-chat-summary" role="status">
            {summary}
          </p>
          {task.error && (
            <p role="alert" className="citation-chat-error">
              {task.error}
            </p>
          )}
          <div className="citation-chat-actions">
            <UiButton plain onPress={() => onView(id)} disabled={!document}>
              查看文件
            </UiButton>
            {download}
            {document && !completed && !task.busy && (
              <UiButton
                plain
                data-analyze-citations
                onPress={() => void task.analyze()}
              >
                {document.analysisStatus === "not_started"
                  ? "生成标注"
                  : "重试生成"}
              </UiButton>
            )}
          </div>
        </section>
      </div>
      <Drawer
        title={filename}
        open={viewing}
        onClose={onClose}
        mask={false}
        width="min(720px, 100vw)"
        className="citation-file-drawer"
        closable={false}
        extra={
          <UiButton plain aria-label="关闭文件预览" onPress={onClose}>
            关闭
          </UiButton>
        }
        destroyOnHidden
      >
        {document && (
          <>
            <p className="citation-preview-caption">HTML 预览</p>
            <CitationPreview
              html={document.previewHtml}
              selectedId={selected}
              onSelect={setSelected}
            />
            {task.error && (
              <p role="alert" className="citation-chat-error">
                {task.error}
              </p>
            )}
            <div className="citation-file-actions">{download}</div>
          </>
        )}
      </Drawer>
    </article>
  );
}
