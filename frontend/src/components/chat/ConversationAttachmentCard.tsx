import { lazy, Suspense, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { WtIcon } from "@mache-hangar/components/react";
import { citationsApi } from "../../services/citations-api";
import { errorText } from "../../services/operations-api";
import type { CitationDocument, CitationDocumentSummary } from "../../types/citations";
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

function AttachmentPreview({
  id,
  filename,
  open,
  onClose,
  onSummary,
}: {
  id: string;
  filename: string;
  open: boolean;
  onClose: () => void;
  onSummary: (summary: CitationDocumentSummary) => void;
}) {
  const [document, setDocument] = useState<CitationDocument>();
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string>();
  useEffect(() => {
    if (!open || document) return;
    const controller = new AbortController();
    void citationsApi.get(id, controller.signal).then(
      value => {
        if (controller.signal.aborted) return;
        setDocument(value);
        setError('');
        onSummary({ counts: value.counts, analysisStatus: value.analysisStatus });
      },
      failure => { if (!controller.signal.aborted) setError(errorText(failure)); },
    );
    return () => controller.abort();
  }, [document, id, onSummary, open]);

  return <>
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
        <CitationPreview html={document.previewHtml} selectedId={selected} onSelect={setSelected} />
      </Suspense>
    ) : !error && <p className="citation-file-notice" role="status">正在读取文件…</p>}
    {error && <p role="alert" className="citation-file-notice citation-chat-error">{error}</p>}
  </>;
}

export function ConversationAttachmentCard({
  id,
  filename,
  previewSlot,
  previewOpen,
  onView,
  onClose,
}: {
  id: string;
  filename: string;
  previewSlot: HTMLElement | null;
  previewOpen: boolean;
  onView: (id: string) => void;
  onClose: () => void;
}) {
  const [metadata, setMetadata] = useState<CitationDocumentSummary>();
  useEffect(() => {
    const controller = new AbortController();
    void citationsApi.summary(id, controller.signal).then(
      ({ counts, analysisStatus }) => { if (!controller.signal.aborted) setMetadata({ counts, analysisStatus }); },
      () => { /* The filename and preview are still available. */ },
    );
    return () => controller.abort();
  }, [id]);
  const annotationCount = metadata?.counts.accepted ?? 0;
  const annotated = metadata?.analysisStatus === "completed";
  const summary = annotationCount > 0 ? `包含 ${annotationCount} 处引用标注。` : undefined;
  return (
    <article
      className="message assistant citation-message"
      aria-label="助手回复"
      data-citation-document={id}
    >
      <div className="avatar" aria-hidden="true">
        ↻
      </div>
      <div className="message-main">
        <section
          className="citations-workspace citation-chat-workspace"
          aria-label={filename + " 附件"}
        >
          <strong className="citation-chat-filename">{filename}</strong>
          {summary && <p className="citation-chat-summary">{summary}</p>}
          <div className="citation-chat-actions">
            <UiButton
              plain
              onPress={() => onView(id)}
              aria-expanded={previewOpen}
              aria-controls={previewSlot ? previewSlot.id : undefined}
            >
              查看文件
            </UiButton>
            {annotated && (
              <UiButton
                data-download-citations
                onPress={() => downloadHtml(id, filename)}
              >
                下载 HTML
              </UiButton>
            )}
          </div>
        </section>
      </div>
      {previewSlot && createPortal(
        <AttachmentPreview key={id} id={id} filename={filename} open={previewOpen} onClose={onClose} onSummary={setMetadata} />,
        previewSlot,
      )}
    </article>
  );
}
