import { useAssistantState } from "@/components/assistant";
import type { HtmlEditorElement } from "@/components/editor/HtmlEditor";
import { WtNotificationService } from "@mache-hangar/components/react";
import type { HtmlEditorMode } from "../editor/index";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import { extractTargetAmendments } from "../models/editor/amendments";
import { DocumentAssistant } from "../components/editor/DocumentAssistant";
import { DocumentEditor } from "../components/editor/DocumentEditor";
import { EditorHeader } from "../components/editor/EditorHeader";
import type { EditorSelectionContext } from "../types/editor-selection";
import { useDocument } from "../hooks/editor/useDocument";
import { EditorWorkspaceLayout } from "../layouts/EditorWorkspaceLayout";
import { useAssistantPanelResize } from "../hooks/editor/useAssistantPanelResize";
import { useAmendmentValidation } from "../hooks/editor/useAmendmentValidation";
import { useTargetValidationStyles } from "../hooks/editor/useTargetValidationStyles";

export default function DocumentWorkspacePage() {
  const { id: reviewCaseId } = useParams<{ id: string }>();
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
      assistant={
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
      }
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
          pdfUrl={documentState.pdfUrl}
          title={documentTitle}
          onClose={() => window.close()}
          onSave={() => void handleSave()}
        />
      }
    />
  );
}
