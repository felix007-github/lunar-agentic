import { Empty } from "antd";
import { useEffect, useRef } from "react";
import { CitationPreview } from "@/components/citations/CitationPreview";
import { UiButton } from "@/components/common/UiButton";
import { WtNotificationService } from "@mache-hangar/components/react";
import { AssistantPanel } from "@/components/assistant";
import { EditorHeader } from "@/components/editor/EditorHeader";
import { EditorWorkspaceLayout } from "@/layouts/EditorWorkspaceLayout";
import { useAssistantPanelResize } from "@/hooks/editor/useAssistantPanelResize";
import { hasReviewableHtml } from "@/models/library-review";
import { downloadLibraryItem, libraryApi } from "@/services/library-api";
import type { LibraryItemContent } from "@/types/library";
import "@/components/editor/document-assistant.scss";
import "@/assets/styles/pages/library-material-review.scss";

const noop = () => undefined;

export function LibraryMaterialPreview({
  detail: { item, content },
  onClose,
}: Readonly<{ detail: LibraryItemContent; onClose: () => void }>) {
  const layoutRef = useRef<HTMLElement>(null);
  const editorColumnRef = useRef<HTMLElement>(null);
  const { isResizing, layoutStyle, resizerProps } = useAssistantPanelResize({ layoutRef, editorColumnRef });
  const isPdf = item.contentType === "application/pdf";
  const pdf = isPdf ? item : item.files?.find(file => file.contentType === "application/pdf");
  const title = item.title || item.filename || "人工审核";
  const source = item.sources?.find(entry => entry.sourceId === item.sourceId) ?? item.sources?.[0];

  useEffect(() => {
    document.title = `${title} - Lunar Agent`;
  }, [title]);

  return <EditorWorkspaceLayout
    layoutRef={layoutRef}
    layoutStyle={layoutStyle}
    isAssistantResizing={isResizing}
    resizerProps={resizerProps}
    workspaceHeader={<EditorHeader title={title} canSave={false} saving={false}
      pdfUrl={pdf ? libraryApi.pdfPreviewUrl(pdf.id) : undefined}
      onClose={onClose} onSave={noop}
      actions={<UiButton plain onPress={() => {
          void downloadLibraryItem(item).catch(failure => WtNotificationService.error(failure instanceof Error ? failure.message : "下载失败，请重试。"));
        }}>下载资料</UiButton>} />}
    assistant={<AssistantPanel ariaLabel="AI document assistant" className="document-assistant"
      chat={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前资料为只读原文，暂不支持 AI 编辑。" />} />}
    editor={<section ref={editorColumnRef} className="document-page__editor library-material-review" aria-label="资料原文（只读）">
      <div className="library-material-review__content">
        {isPdf ? null
          : !content?.trim() ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该资料暂无正文" />
          : hasReviewableHtml(item) ? <CitationPreview html={content} onSelect={noop} />
          : <pre className="library-material-review__text">{content}</pre>}
        {source && <section className="library-material-review__source" aria-label="资料来源">
          <h2>来源信息</h2>
          <dl>
            <dt>来源编号</dt><dd>{source.sourceId}</dd>
            <dt>标题</dt><dd>{source.title}</dd>
            <dt>地区</dt><dd>{source.jurisdiction}</dd>
            <dt>年份</dt><dd>{source.year || "年份未提供"}</dd>
            <dt>主题</dt><dd>{source.topic}</dd>
          </dl>
        </section>}
      </div>
    </section>}
  />;
}
