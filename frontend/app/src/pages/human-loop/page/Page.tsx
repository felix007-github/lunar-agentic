import { useAssistantState } from "@/components/Assistant";
import type { HtmlEditorElement } from "@/components/HtmlEditor";
import { WtNotificationService } from "@lpcp/components/react";
import type { RichEditorNodeClickDetail } from "@lpcp/html-editor/core";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { extractTargetAmendments } from "../amendments/model";
import { AssistantPanel } from "../assistant/AssistantPanel";
import { DocumentEditor } from "../editor/DocumentEditor";
import { EditorHeader } from "../editor/EditorHeader";
import { RawPreviewDialog } from "../editor/raw-preview/RawPreviewDialog";
import type { EditorSelectionContext } from "../editor/selection-context";
import { useDocument } from "../document/useDocument";
import { PageLayout } from "../layout/PageLayout";
import { useAssistantPanelResize } from "../layout/useAssistantPanelResize";
import { useAmendmentValidation } from "../validation/useAmendmentValidation";
import { useTargetValidationStyles } from "../validation/useTargetValidationStyles";

export default function Page() {
  const { id: reviewCaseId } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const layoutRef = useRef<HTMLElement>(null);
  const editorColumnRef = useRef<HTMLElement>(null);
  const htmlEditorRef = useRef<HtmlEditorElement>(null);
  const lastEditorTargetRef = useRef<RichEditorNodeClickDetail | undefined>(
    undefined,
  );
  const [rawPreview, setRawPreview] = useState<{
    content: string;
    revealTarget?: RichEditorNodeClickDetail;
  }>();
  const [editorSelectionContext, setEditorSelectionContext] =
    useState<EditorSelectionContext>();
  const [saving, setSaving] = useState(false);
  const {
    canSave,
    document: documentState,
    saveTargetHtml,
    updateTargetHtml,
  } = useDocument(reviewCaseId);
  const {
    documentId,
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
    document.title = `Wukong Redline - ${documentTitle}`;
  }, [documentTitle]);

  useEffect(() => {
    const frameId = window.requestAnimationFrame(() => {
      resetAiPreview();
      lastEditorTargetRef.current = undefined;
      setEditorSelectionContext(undefined);
      setRawPreview(undefined);
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [documentId, resetAiPreview]);

  const handleOpenRawPreview = useCallback(async () => {
    try {
      const currentHtml = await htmlEditorRef.current?.getHtml();
      setRawPreview({
        content: currentHtml ?? targetDocumentHtml,
        revealTarget: lastEditorTargetRef.current,
      });
    } catch (error) {
      WtNotificationService.error(
        error instanceof Error
          ? error.message
          : "Failed to open the document HTML.",
      );
    }
  }, [targetDocumentHtml]);

  const handleEditorNodeClick = useCallback(
    (detail: RichEditorNodeClickDetail) => {
      lastEditorTargetRef.current = detail;
    },
    [],
  );

  const handleDismissSelectionContext = useCallback(() => {
    setEditorSelectionContext(undefined);
    void htmlEditorRef.current?.releaseAiSelection();
  }, []);

  const handleApplyRawHtml = useCallback(
    (html: string) => {
      resetAiPreview();
      updateTargetHtml(html);
      setRawPreview(undefined);
    },
    [resetAiPreview, updateTargetHtml],
  );

  const handleEditorAccepted = useCallback(async () => {
    const currentHtml = await htmlEditorRef.current?.getHtml();
    if (currentHtml) {
      updateTargetHtml(currentHtml);
    }
  }, [updateTargetHtml]);

  const handleSave = useCallback(async () => {
    if (!canSave || saving) {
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
      const currentHtml = await htmlEditorRef.current?.getHtml();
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
    <>
      <PageLayout
      assistant={
        <AssistantPanel
          documentId={documentId}
          editorMode="rich"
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
      }
      editor={
        <DocumentEditor
          content={targetDocumentHtml}
          editorRef={htmlEditorRef}
          sectionRef={editorColumnRef}
          onAiEditPreviewChange={handleAiPreviewChange}
          onEditorNodeClick={handleEditorNodeClick}
          onOpenRawPreview={() => void handleOpenRawPreview()}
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
          canSave={canSave}
          saving={saving}
          title={documentTitle}
          onClose={() => navigate("/files-center", { replace: true })}
          onSave={() => void handleSave()}
        />
      }
      />
      {rawPreview ? (
        <RawPreviewDialog
          content={rawPreview.content}
          revealTarget={rawPreview.revealTarget}
          onApply={handleApplyRawHtml}
          onClose={() => setRawPreview(undefined)}
        />
      ) : null}
    </>
  );
}
