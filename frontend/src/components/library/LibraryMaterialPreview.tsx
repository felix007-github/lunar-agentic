import { WtIcon } from "@mache-hangar/components/react";
import { Empty, Tooltip } from "antd";
import { useEffect, useRef, type ReactNode } from "react";
import { CitationPreview } from "@/components/citations/CitationPreview";
import { UiButton } from "@/components/common/UiButton";
import { notify } from "@/utils/notifications";
import { AssistantPanel } from "@/components/assistant";
import { EditorHeader } from "@/components/editor/EditorHeader";
import { EditorWorkspaceLayout } from "@/layouts/EditorWorkspaceLayout";
import { useAssistantPanelResize } from "@/hooks/editor/useAssistantPanelResize";
import type { ContractCitation } from "@/models/contract-citation";
import { hasReviewableHtml } from "@/models/library-review";
import { downloadLibraryItem, libraryApi } from "@/services/library-api";
import type { LibraryItemContent } from "@/types/library";
import "@/components/editor/document-assistant.scss";
import "@/assets/styles/pages/library-material-review.scss";

const noop = () => undefined;

export function LibraryMaterialPreview({
  detail: { item, content },
  onClose,
  editPresence,
  contractCitation,
  workspaceNotice,
}: Readonly<{
  detail: LibraryItemContent;
  onClose: () => void;
  editPresence?: ReactNode;
  contractCitation?: ContractCitation;
  workspaceNotice?: ReactNode;
}>) {
  const layoutRef = useRef<HTMLElement>(null);
  const editorColumnRef = useRef<HTMLElement>(null);
  const { isResizing, layoutStyle, resizerProps } = useAssistantPanelResize({ layoutRef, editorColumnRef });
  const isPdf = item.fileType === "application/pdf";
  const pdfCitation = isPdf && contractCitation?.page !== undefined
    ? { page: contractCitation.page, quote: contractCitation.quote }
    : undefined;
  const pdfUrl = libraryApi.pdfPreviewUrl(item.id, pdfCitation?.page);
  const hasHtml = hasReviewableHtml(item);
  const sharedPermissionMessage = item.intakeSource === "manual_upload"
    ? "这份文档由其他用户上传，您暂无修改权限。"
    : "这份文档来自其他用户的工作区，您暂无修改权限。";
  const assistantMessage = hasHtml && !item.canEdit
    ? item.canOpenPrivateWorkspace ? "您的账号暂无文档修改权限。" : sharedPermissionMessage
    : "当前资料为只读原文，暂不支持 AI 编辑。";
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
    workspaceNotice={workspaceNotice}
    workspaceHeader={<EditorHeader title={title} canSave={false} saving={false}
      editPresence={editPresence}
      onClose={onClose} onSave={noop}
      actions={<>
        {isPdf && <Tooltip title="Open PDF in a new tab" placement="left"
          trigger={["hover", "focus"]} getPopupContainer={trigger => trigger.ownerDocument.body}>
          <span className="library-material-review__pdf-action">
            <UiButton aria-label="Open PDF in a new tab" plain size="medium"
              onPress={() => window.open(pdfUrl, "_blank", "noopener,noreferrer")}
              style={{ width: "32px", height: "32px", padding: 0, justifyContent: "center" }}>
              <WtIcon slot="before" name="file_document_filled" size="20px" aria-hidden="true" />
            </UiButton>
          </span>
        </Tooltip>}
        <UiButton plain onPress={() => {
          void downloadLibraryItem(item).catch(failure => notify.error(failure instanceof Error ? failure.message : "下载失败，请重试。"));
        }}>下载资料</UiButton>
      </>} />}
    assistant={<AssistantPanel ariaLabel="AI document assistant" className="document-assistant"
      chat={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={assistantMessage} />} />}
    editor={<section ref={editorColumnRef} className="document-page__editor library-material-review" aria-label="资料原文（只读）">
      <div className="library-material-review__content">
        {isPdf ? pdfCitation && <div className="library-material-review__pdf">
          <section className="library-material-review__pdf-evidence" aria-label="PDF 引用依据">
            <h2>原文依据 · 第 {pdfCitation.page} 页</h2>
            <blockquote>{pdfCitation.quote}</blockquote>
          </section>
          <iframe className="library-material-review__pdf-frame" src={pdfUrl}
            title={`PDF 原文，第 ${pdfCitation.page} 页`} referrerPolicy="no-referrer" />
        </div>
          : !content?.trim() ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该资料暂无正文" />
          : hasHtml ? <CitationPreview html={content} onSelect={noop} contractCitation={contractCitation} />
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
