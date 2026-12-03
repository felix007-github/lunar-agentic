import { lazy, Suspense, useState } from "react";
import { createPortal } from "react-dom";
import { WtIcon } from "@mache-hangar/components/react";
import { useCitationTask } from "../../hooks/useCitationTask";
import { citationsApi } from "../../services/citations-api";
import { UiButton } from "../common/UiButton";
import "../../assets/styles/pages/citations.css";

const CitationPreview = lazy(() =>
  import("../citations/CitationPreview").then(module => ({
    default: module.CitationPreview,
  })),
);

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
  previewSlot,
  previewOpen,
  onView,
  onClose,
}: {
  id: string;
  filename: string;
  uploading: boolean;
  previewSlot: HTMLElement | null;
  previewOpen: boolean;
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
            <UiButton
              plain
              onPress={() => onView(id)}
              disabled={!document}
              aria-expanded={previewOpen}
              aria-controls={previewSlot ? previewSlot.id : undefined}
            >
              查看文件
            </UiButton>
            <UiButton
              data-download-citations
              onPress={() => downloadHtml(id, filename)}
              disabled={!completed}
            >
              下载 HTML
            </UiButton>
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
      {previewSlot && createPortal(
        <>
          <header className="citation-file-header">
            <span className="citation-file-icon" aria-hidden="true">
              <WtIcon name="article" size="17px" />
            </span>
            <h2 className="citation-file-name" title={filename}>{filename}</h2>
            <UiButton
              plain
              className="citation-file-close"
              aria-label="关闭文件预览"
              title="关闭文件预览"
              onPress={onClose}
            >
              <WtIcon slot="before" name="clear" size="18px" aria-hidden="true" />
            </UiButton>
          </header>
          {document ? (
            <Suspense fallback={<p className="citation-file-notice" role="status">正在打开文档…</p>}>
              <CitationPreview
                html={document.previewHtml}
                selectedId={selected}
                onSelect={setSelected}
              />
            </Suspense>
          ) : !task.error && <p className="citation-file-notice" role="status">正在读取文件…</p>}
          {task.error && <p role="alert" className="citation-file-notice citation-chat-error">{task.error}</p>}
        </>,
        previewSlot,
      )}
    </article>
  );
}
