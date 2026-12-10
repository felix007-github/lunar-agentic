import { AssistantPanel, useAssistantState } from "@/components/assistant";
import PageLoading from "@/components/common/loading/PageLoading";
import type { HtmlEditorElement } from "@/components/editor/HtmlEditor";
import { LibraryMaterialPreview } from "@/components/library/LibraryMaterialPreview";
import {
  getHumanLoopPath,
  getPrivateReviewCaseId,
  hasReviewableHtml,
  isLibraryItemId,
  pairedReviewContentType,
} from "@/models/library-review";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { libraryApi } from "@/services/library-api";
import type { LibraryItemContent } from "@/types/library";
import { WtNotificationService } from "@mache-hangar/components/react";
import { Alert, Empty } from "antd";
import type { HtmlEditorMode } from "../editor/index";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { extractTargetAmendments } from "../models/editor/amendments";
import { DocumentAssistant } from "../components/editor/DocumentAssistant";
import { DocumentEditor } from "../components/editor/DocumentEditor";
import { EditorHeader } from "../components/editor/EditorHeader";
import type { EditorSelectionContext } from "../types/editor-selection";
import { useDocument, type ReviewDocumentSource } from "../hooks/editor/useDocument";
import { EditorWorkspaceLayout } from "../layouts/EditorWorkspaceLayout";
import { useAssistantPanelResize } from "../hooks/editor/useAssistantPanelResize";
import { useAmendmentValidation } from "../hooks/editor/useAmendmentValidation";
import { useTargetValidationStyles } from "../hooks/editor/useTargetValidationStyles";

export default function DocumentWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const closeDocument = useCallback(() => {
    window.close();
    window.setTimeout(() => {
      if (!window.closed) void navigate("/files-center", { replace: true });
    }, 0);
  }, [navigate]);

  if (id && isLibraryItemId(id)) {
    return <LibraryWorkspace key={id} itemId={id} onClose={closeDocument} />;
  }
  return <ReviewCaseWorkspace key={id} source={{ reviewCaseId: id }} onClose={closeDocument} />;
}

async function readReviewContent(detail: LibraryItemContent, signal: AbortSignal) {
  const { item } = detail;
  if (item.contentType !== pairedReviewContentType) return detail;
  const html = item.files?.find(file => file.contentType.startsWith("text/html"));
  if (!html) throw new Error("配对资料缺少 HTML 文件。");
  const result = await libraryApi.item(html.id, signal);
  if (!result.success || !result.data) throw new Error(result.message || "无法读取配对 HTML。");
  if (!result.data.item.contentType.startsWith("text/html")) {
    throw new Error("配对 HTML 格式与资料信息不一致。");
  }
  return { item, content: result.data.content };
}

function LibraryWorkspace({ itemId, onClose }: Readonly<{ itemId: string; onClose: () => void }>) {
  const navigate = useNavigate();
  const [error, setError] = useState<string>();
  const [detail, setDetail] = useState<LibraryItemContent>();

  useEffect(() => {
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);

    async function openReview() {
      const result = await libraryApi.item(itemId, signal);
      if (signal.aborted) return;
      if (!result.success || !result.data) throw new Error(result.message || "无法读取资料。");

      const { item } = result.data;
      if (item.requiresReview) {
        const opened = await libraryApi.openHtmlReview(item.id, signal);
        if (signal.aborted) return;
        const nextId = opened.data?.itemId;
        if (!opened.success || !nextId || nextId === itemId) {
          throw new Error(opened.message || "无法打开人工审核。");
        }
        await navigate(getHumanLoopPath(nextId), { replace: true });
        return;
      }
      const loaded = getPrivateReviewCaseId(item) ? result.data : await readReviewContent(result.data, signal);
      if (!signal.aborted) setDetail(loaded);
    }

    void openReview().catch((failure: unknown) => {
      if (!signal.aborted) {
        setError(failure instanceof Error ? failure.message : "无法打开人工审核。");
      }
    });
    return () => controller.abort();
  }, [itemId, navigate]);

  if (error) {
    return <Alert type="error" showIcon message="无法打开人工审核" description={error}
      action={<Link to="/files-center" replace>返回资料库</Link>} />;
  }
  if (!detail) return <PageLoading text="正在打开人工审核…" />;
  const privateCaseId = getPrivateReviewCaseId(detail.item);
  if (privateCaseId) {
    const pdf = detail.item.files?.find(file => file.contentType === "application/pdf");
    return <ReviewCaseWorkspace source={{ reviewCaseId: privateCaseId }} onClose={onClose}
      pdfUrl={pdf ? libraryApi.pdfPreviewUrl(pdf.id) : undefined} />;
  }
  if (detail.item.canEdit && hasReviewableHtml(detail.item)) {
    return <ReviewCaseWorkspace source={{ libraryReview: detail }} onClose={onClose} />;
  }
  return <LibraryMaterialPreview detail={detail} onClose={onClose} />;
}

function ReviewCaseWorkspace({ source, onClose, pdfUrl }: Readonly<{
  source: ReviewDocumentSource;
  onClose: () => void;
  pdfUrl?: string;
}>) {
  const layoutRef = useRef<HTMLElement>(null);
  const editorColumnRef = useRef<HTMLElement>(null);
  const htmlEditorRef = useRef<HtmlEditorElement>(null);
  const switchingEditorRef = useRef<HtmlEditorElement | null>(null);
  const [editorMode, setEditorMode] = useState<HtmlEditorMode>("rich");
  const [modeSwitching, setModeSwitching] = useState(false);
  const [editorSelectionContext, setEditorSelectionContext] =
    useState<EditorSelectionContext>();
  const [saving, setSaving] = useState(false);
  const {
    canSave,
    document: documentState,
    saveTargetHtml,
    updateTargetHtml,
  } = useDocument(source);
  const {
    documentId,
    initialHtml,
    error: documentError,
    sourceHtml,
    status: documentStatus,
    targetHtml: targetDocumentHtml,
    title: documentTitle,
  } = documentState;
  const {
    hasPendingPreview,
    onPreviewChange: handleAiPreviewChange,
    preview: aiPreview,
    resetPreview: resetAiPreview,
  } = useAssistantState();

  const targetAmendments = useMemo(
    () => extractTargetAmendments(targetDocumentHtml),
    [targetDocumentHtml],
  );
  const {
    runValidation,
    uploadValidationSkill,
    validatingIds,
    validationResults,
  } = useAmendmentValidation({
    editorRef: htmlEditorRef,
    sourceHtml,
    targetHtml: targetDocumentHtml,
  });
  const targetNodeValidationStyles = useTargetValidationStyles(
    targetAmendments,
    validatingIds,
    validationResults,
  );
  const { isResizing, layoutStyle, resizerProps } = useAssistantPanelResize({
    editorColumnRef,
    layoutRef,
  });

  useEffect(() => {
    document.title = `lunar-agent - ${documentTitle}`;
  }, [documentTitle]);

  useEffect(() => {
    const frameId = window.requestAnimationFrame(() => {
      resetAiPreview();
      setEditorSelectionContext(undefined);
      setEditorMode("rich");
      setModeSwitching(false);
      switchingEditorRef.current = null;
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [documentId, resetAiPreview]);

  const handleEditorModeChange = useCallback(async (mode: HtmlEditorMode) => {
    const editor = htmlEditorRef.current;
    if (!editor || switchingEditorRef.current || saving) return false;
    if (mode === editorMode) return true;
    if (hasPendingPreview) {
      WtNotificationService.warning(
        "Please accept or reject the pending AI edit before switching views.",
      );
      return false;
    }
    switchingEditorRef.current = editor;
    setModeSwitching(true);
    try {
      const didChangeMode = await editor.setEditorMode(mode);
      if (didChangeMode && htmlEditorRef.current === editor) {
        setEditorMode(mode);
        setEditorSelectionContext(undefined);
        return true;
      }
      return false;
    } catch (error) {
      WtNotificationService.error(
        error instanceof Error ? error.message : "Failed to switch editor views.",
      );
      return false;
    } finally {
      if (switchingEditorRef.current === editor) {
        switchingEditorRef.current = null;
        setModeSwitching(false);
      }
    }
  }, [editorMode, hasPendingPreview, saving]);

  const handleDismissSelectionContext = useCallback(() => {
    setEditorSelectionContext(undefined);
    void htmlEditorRef.current?.releaseAiSelection();
  }, []);

  const handleEditorAccepted = useCallback(async () => {
    const currentHtml = await htmlEditorRef.current?.getHtml();
    if (currentHtml) {
      updateTargetHtml(currentHtml);
    }
  }, [updateTargetHtml]);

  const handleSave = useCallback(async () => {
    if (!canSave || saving || switchingEditorRef.current) {
      return;
    }
    if (hasPendingPreview) {
      WtNotificationService.warning(
        "Please accept or reject the pending AI edit before saving.",
      );
      return;
    }

    setSaving(true);
    try {
      const editor = htmlEditorRef.current;
      const currentHtml = await editor?.getHtml();
      if (!currentHtml) {
        throw new Error("The editor did not return HTML to save.");
      }
      await saveTargetHtml(currentHtml);
      WtNotificationService.success("HTML saved.");
    } catch (error) {
      WtNotificationService.error(
        error instanceof Error ? error.message : "Failed to save HTML.",
      );
    } finally {
      setSaving(false);
    }
  }, [canSave, hasPendingPreview, saveTargetHtml, saving]);

  return (
    <EditorWorkspaceLayout
      assistant={source.libraryReview ? (
        <AssistantPanel ariaLabel="AI document assistant" className="document-assistant"
          chat={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="可以编辑和保存正文。助手在资料所有者的工作区可用。" />} />
      ) : (
        <DocumentAssistant
          documentId={documentId}
          editorMode={modeSwitching ? "raw" : editorMode}
          editorRef={htmlEditorRef}
          onAccepted={() => void handleEditorAccepted()}
          onDismissSelectionContext={handleDismissSelectionContext}
          preview={aiPreview}
          selectionContext={editorSelectionContext}
          validatingIds={validatingIds}
          validationResults={validationResults}
          validationAvailable={Boolean(sourceHtml)}
          onPreviewChange={handleAiPreviewChange}
          onRunValidation={runValidation}
          onUploadValidationSkill={uploadValidationSkill}
        />
      )}
      editor={
        <DocumentEditor
          key={documentId}
          content={initialHtml}
          editorMode={editorMode}
          modeSwitching={modeSwitching}
          modeDisabled={modeSwitching || saving || !canSave}
          editorRef={htmlEditorRef}
          sectionRef={editorColumnRef}
          onAiEditPreviewChange={handleAiPreviewChange}
          onModeChange={handleEditorModeChange}
          onSelectionContextChange={setEditorSelectionContext}
        />
      }
      isAssistantResizing={isResizing}
      loadError={documentError}
      loading={documentStatus === "loading"}
      layoutRef={layoutRef}
      layoutStyle={layoutStyle}
      resizerProps={resizerProps}
      validationStyles={targetNodeValidationStyles}
      workspaceHeader={
        <EditorHeader
          canSave={canSave && !modeSwitching}
          saving={saving}
          pdfUrl={pdfUrl ?? documentState.pdfUrl}
          title={documentTitle}
          onClose={onClose}
          onSave={() => void handleSave()}
        />
      }
    />
  );
}
