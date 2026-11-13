import { useAssistantState } from "@/components/Assistant";
import type { HtmlEditorElement } from "@/components/HtmlEditor";
import { WtNotificationService } from "@mache-hangar/components/react";
import type { HtmlEditorMode } from "@lpcp/html-editor/core";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { extractTargetAmendments } from "../amendments/model";
import { AssistantPanel } from "../assistant/AssistantPanel";
import { DocumentEditor } from "../editor/DocumentEditor";
import { EditorHeader } from "../editor/EditorHeader";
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
      if (editorMode !== "rich") {
        // Saving refreshes the content prop; restore the user's current view afterwards.
        await new Promise<void>(resolve => window.requestAnimationFrame(() => resolve()));
        if (htmlEditorRef.current === editor) {
          const restored = await editor?.setEditorMode(editorMode);
          if (!restored) setEditorMode("rich");
        }
      }
      WtNotificationService.success("HTML saved.");
    } catch (error) {
      WtNotificationService.error(
        error instanceof Error ? error.message : "Failed to save HTML.",
      );
    } finally {
      setSaving(false);
    }
  }, [canSave, editorMode, hasPendingPreview, saveTargetHtml, saving]);

  return (
    <PageLayout
      assistant={
        <AssistantPanel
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
      }
      editor={
        <DocumentEditor
          key={documentId}
          content={targetDocumentHtml}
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
          title={documentTitle}
          onClose={() => navigate("/files-center", { replace: true })}
          onSave={() => void handleSave()}
        />
      }
    />
  );
}
