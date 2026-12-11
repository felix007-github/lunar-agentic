import { canEditDocuments } from "@/auth/types";
import { useAuth } from "@/auth/useAuth";
import { AssistantPanel, useAssistantState } from "@/components/assistant";
import PageLoading from "@/components/common/loading/PageLoading";
import type { HtmlEditorElement } from "@/components/editor/HtmlEditor";
import { LibraryMaterialPreview } from "@/components/library/LibraryMaterialPreview";
import { readContractCitationLink, resolveContractCitation, type ContractCitation } from "@/models/contract-citation";
import {
  getHumanLoopPath,
  getPrivateReviewCaseId,
  hasReviewableHtml,
  isLibraryItemId,
} from "@/models/library-review";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { reviewCaseChatHistory } from "@/services/chat-history-api";
import { documentEditLeaseUrl, DocumentEditLeaseLost, DocumentEditPermissionDenied } from "@/services/document-edit-lease";
import { libraryApi } from "@/services/library-api";
import type { LibraryItemContent } from "@/types/library";
import { notify } from "@/utils/notifications";
import { Alert, Empty, Modal } from "antd";
import type { HtmlEditorMode } from "../editor/index";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { extractTargetAmendments } from "../models/editor/amendments";
import { DocumentAssistant } from "../components/editor/DocumentAssistant";
import { DocumentEditor } from "../components/editor/DocumentEditor";
import { DocumentLeaveDialog, DocumentPersistenceNotice, DocumentSaveStatus } from "../components/editor/DocumentPersistenceNotice";
import { EditorHeader } from "../components/editor/EditorHeader";
import { DocumentEditPresence } from "../components/editor/DocumentEditPresence";
import type { EditorSelectionContext } from "../types/editor-selection";
import { useDocument, type ReviewDocumentSource } from "../hooks/editor/useDocument";
import { EditorWorkspaceLayout } from "../layouts/EditorWorkspaceLayout";
import { useAssistantPanelResize } from "../hooks/editor/useAssistantPanelResize";
import { useAmendmentValidation } from "../hooks/editor/useAmendmentValidation";
import { useTargetValidationStyles } from "../hooks/editor/useTargetValidationStyles";
import { useDocumentNavigation } from "../hooks/editor/useDocumentNavigation";
import { useDocumentEditLease } from "../hooks/editor/useDocumentEditLease";
import { useRevealContractCitation } from "../hooks/editor/useRevealContractCitation";

export default function DocumentWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { hash, state } = useLocation();
  const reference = useMemo(() => readContractCitationLink(hash), [hash]);
  // A newly opened review can have a different ID from the file cited by Assistant.
  const originalItemId: unknown = state?.contractCitationItemId;
  const citationItemId = reference && id && isLibraryItemId(id)
    ? typeof originalItemId === "string" && isLibraryItemId(originalItemId) ? originalItemId : id
    : undefined;
  const [resolved, setResolved] = useState<{ hash: string; itemId: string; citation: ContractCitation }>();
  const contractCitation = resolved?.hash === hash && resolved.itemId === citationItemId ? resolved.citation : undefined;
  useEffect(() => {
    if (!reference || !citationItemId) return;
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    void resolveContractCitation(reference, citationItemId, signal).then(citation => {
      if (!signal.aborted && citation) setResolved({ hash, itemId: citationItemId, citation });
    }).catch(() => undefined);
    return () => controller.abort();
  }, [citationItemId, hash, reference]);
  const closeDocument = useCallback(() => {
    window.close();
    window.setTimeout(() => {
      if (!window.closed) void navigate("/files-center", { replace: true });
    }, 0);
  }, [navigate]);

  if (id && isLibraryItemId(id)) {
    return <LibraryWorkspace key={id} itemId={id} onClose={closeDocument}
      contractCitation={contractCitation} citationItemId={citationItemId} />;
  }
  return <ReviewCaseWorkspace key={id} source={{ reviewCaseId: id }} onClose={closeDocument} />;
}

function LibraryWorkspace({ itemId, onClose, contractCitation, citationItemId }: Readonly<{
  itemId: string;
  onClose: () => void;
  contractCitation?: ContractCitation;
  citationItemId?: string;
}>) {
  const navigate = useNavigate();
  const { hash } = useLocation();
  const { user } = useAuth();
  const mayEdit = canEditDocuments(user);
  const [error, setError] = useState<string>();
  const [detail, setDetail] = useState<LibraryItemContent>();
  const openedEditableItem = useRef(false);

  useEffect(() => {
    // Keep the editor and its draft mounted when editing permission is revoked.
    if (openedEditableItem.current) return;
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
        if (opened.status === 403) {
          setDetail({ ...result.data, item: { ...item, canEdit: false, requiresReview: false } });
          return;
        }
        const nextId = opened.data?.itemId;
        if (!opened.success || !nextId || nextId === itemId) {
          throw new Error(opened.message || "无法打开人工审核。");
        }
        await navigate(getHumanLoopPath(nextId) + hash, {
          replace: true,
          state: citationItemId ? { contractCitationItemId: citationItemId } : undefined,
        });
        return;
      }
      openedEditableItem.current = item.canEdit;
      setDetail(result.data);
      setError(undefined);
    }

    void openReview().catch((failure: unknown) => {
      if (!signal.aborted) {
        setError(failure instanceof Error ? failure.message : "无法打开人工审核。");
      }
    });
    return () => controller.abort();
  }, [citationItemId, hash, itemId, mayEdit, navigate]);

  if (error) {
    return <Alert type="error" showIcon message="无法打开人工审核" description={error}
      action={<Link to="/files-center" replace>返回资料库</Link>} />;
  }
  if (!detail) return <PageLoading text="正在打开人工审核…" />;
  const privateCaseId = getPrivateReviewCaseId(detail.item);
  if (privateCaseId) {
    const pdf = detail.item.files?.find(file => file.fileType === "application/pdf");
    return <ReviewCaseWorkspace source={{ reviewCaseId: privateCaseId }} onClose={onClose}
      pdfUrl={pdf ? libraryApi.pdfPreviewUrl(pdf.id) : undefined} contractCitation={contractCitation} />;
  }
  if (detail.item.canEdit && hasReviewableHtml(detail.item)) {
    return <ReviewCaseWorkspace source={{ libraryReview: detail }} onClose={onClose} contractCitation={contractCitation} />;
  }
  return <LibraryReadOnlyWorkspace detail={detail} onClose={onClose} contractCitation={contractCitation} />;
}

function LibraryReadOnlyWorkspace({ detail, onClose, contractCitation }: Readonly<{
  detail: LibraryItemContent;
  onClose: () => void;
  contractCitation?: ContractCitation;
}>) {
  const url = hasReviewableHtml(detail.item) ? documentEditLeaseUrl(detail.item.id, true) : undefined;
  const lease = useDocumentEditLease(url, false);
  return <LibraryMaterialPreview detail={detail} onClose={onClose} contractCitation={contractCitation}
    editPresence={lease.editor ? <DocumentEditPresence state="locked" editor={lease.editor} /> : undefined} />;
}

function ReviewCaseWorkspace({ source, onClose, pdfUrl, contractCitation }: Readonly<{
  source: ReviewDocumentSource;
  onClose: () => void;
  pdfUrl?: string;
  contractCitation?: ContractCitation;
}>) {
  const { user, revalidate } = useAuth();
  const mayEdit = canEditDocuments(user);
  const layoutRef = useRef<HTMLElement>(null);
  const editorColumnRef = useRef<HTMLElement>(null);
  const htmlEditorRef = useRef<HtmlEditorElement>(null);
  const switchingEditorRef = useRef<HtmlEditorElement | null>(null);
  const [editorMode, setEditorMode] = useState<HtmlEditorMode>("rich");
  const [modeSwitching, setModeSwitching] = useState(false);
  const [editorSelectionContext, setEditorSelectionContext] =
    useState<EditorSelectionContext>();
  const [saving, setSaving] = useState(false);
  const saveInProgress = useRef(false);
  const operationSequence = useRef(0);
  const [sourceExportBlocked, setSourceExportBlocked] = useState(false);
  const [modal, modalContext] = Modal.useModal();
  const {
    canSave: documentReady,
    document: documentState,
    saveTargetHtml,
    updateTargetHtml,
    isDirty,
    conflict,
    recoveryDraft,
    draftError,
    restoreDraft,
    discardDraft,
    reloadDocument,
    prepareToEdit,
    flushDraft,
  } = useDocument(source);
  const {
    documentId,
    initialHtml,
    error: documentError,
    sourceHtml,
    status: documentStatus,
    targetHtml: targetDocumentHtml,
    title: documentTitle,
    editorRevision,
    version,
  } = documentState;
  useRevealContractCitation(htmlEditorRef, documentReady && editorMode === "rich" ? contractCitation : undefined, editorRevision);
  const leaseUrl = documentReady ? documentEditLeaseUrl(documentId, Boolean(source.libraryReview)) : undefined;
  const { state: editState, editor: editingUser, currentLeaseId, retry: retryEditLease } =
    useDocumentEditLease(leaseUrl, mayEdit, prepareToEdit, revalidate);
  const canEdit = documentReady && mayEdit && editState === "editing";
  const {
    hasPendingPreview,
    onPreviewChange: handleAiPreviewChange,
    preview: aiPreview,
    resetPreview: resetAiPreview,
  } = useAssistantState();
  const navigation = useDocumentNavigation({
    shouldBlock: isDirty || hasPendingPreview || saving || sourceExportBlocked,
    flushDraft,
    onClose,
  });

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

  useEffect(() => () => { operationSequence.current += 1; }, []);

  useEffect(() => {
    const editor = htmlEditorRef.current;
    if (canEdit || !editor) return;
    void editor.releaseAiSelection().catch(() => undefined);
    if (hasPendingPreview) void editor.rejectAiEditPreview().catch(() => undefined);
  }, [canEdit, hasPendingPreview]);

  useEffect(() => {
    const frameId = window.requestAnimationFrame(() => {
      resetAiPreview();
      setEditorSelectionContext(undefined);
      setEditorMode("rich");
      setModeSwitching(false);
      switchingEditorRef.current = null;
      setSourceExportBlocked(false);
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [documentId, editorRevision, resetAiPreview]);

  const handleEditorModeChange = useCallback(async (mode: HtmlEditorMode) => {
    const editor = htmlEditorRef.current;
    if (!editor || switchingEditorRef.current || saving) return false;
    if (mode === editorMode) return true;
    if (hasPendingPreview) {
      notify.warning(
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
      notify.error(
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
    const currentHtml = await htmlEditorRef.current?.getHtmlSnapshot();
    if (currentHtml !== undefined && currentLeaseId()) {
      updateTargetHtml(currentHtml);
    }
  }, [currentLeaseId, updateTargetHtml]);

  const handleSave = useCallback(async () => {
    if (!canEdit || !currentLeaseId() || saveInProgress.current || switchingEditorRef.current) {
      return false;
    }
    if (hasPendingPreview) {
      notify.warning(
        "Please accept or reject the pending AI edit before saving.",
      );
      return false;
    }
    if (conflict) {
      notify.warning("请先加载最新版本并合并修改。");
      return false;
    }

    const operation = ++operationSequence.current;
    const editor = htmlEditorRef.current;
    saveInProgress.current = true;
    setSaving(true);
    try {
      const currentHtml = await editor?.getHtmlSnapshot();
      if (operation !== operationSequence.current || htmlEditorRef.current !== editor) return false;
      if (currentHtml === undefined) {
        throw new Error("The editor did not return HTML to save.");
      }
      const leaseId = currentLeaseId();
      if (!leaseId) throw new DocumentEditLeaseLost();
      updateTargetHtml(currentHtml);
      await saveTargetHtml(currentHtml, leaseId);
      if (operation !== operationSequence.current || htmlEditorRef.current !== editor) return false;
      notify.success("HTML saved.");
      return htmlEditorRef.current === editor && await editor?.getHtmlSnapshot() === currentHtml;
    } catch (error) {
      if (operation !== operationSequence.current) return false;
      if (error instanceof DocumentEditLeaseLost || error instanceof DocumentEditPermissionDenied) retryEditLease();
      notify.error(
        error instanceof Error ? error.message : "Failed to save HTML.",
      );
      return false;
    } finally {
      saveInProgress.current = false;
      if (operation === operationSequence.current) setSaving(false);
    }
  }, [canEdit, conflict, currentLeaseId, hasPendingPreview, retryEditLease, saveTargetHtml, updateTargetHtml]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        event.preventDefault();
        void handleSave();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleSave]);

  const downloadCurrent = async () => {
    try {
      const html = await htmlEditorRef.current?.getHtmlSnapshot();
      if (html === undefined) throw new Error("暂时无法导出当前修改，请稍后重试。");
      const url = URL.createObjectURL(new Blob([html], { type: "text/html;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `${documentTitle.replace(/\.html?$/i, "")}-未保存.html`;
      link.hidden = true;
      document.body.append(link);
      try { link.click(); } finally { link.remove(); }
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      notify.error(error instanceof Error ? error.message : "无法下载当前修改。");
    }
  };

  const reloadLatest = () => {
    modal.confirm({ title: "加载服务器最新版本？", content: "将先尝试保留当前正文草稿，保留失败时继续停留在当前内容。建议先下载当前修改，加载后再对照合并。未接受的 AI 修改建议不会保留。",
      okText: "加载最新版本", cancelText: "继续编辑", onOk: async () => {
        try { await reloadDocument(); }
        catch (error) {
          notify.error(error instanceof Error ? error.message : "无法加载最新版本。");
          throw error;
        }
      },
    });
  };

  const restoreLocalDraft = () => {
    if (!currentLeaseId()) return;
    if (isDirty || hasPendingPreview) {
      modal.confirm({ title: "恢复草稿并替换当前编辑内容？", content: "请先保存或下载当前修改。未接受的 AI 修改建议不会保留。",
        okText: "恢复草稿", cancelText: "继续编辑", onOk: () => { if (currentLeaseId()) restoreDraft(); },
      });
    } else restoreDraft();
  };

  return (
    <EditorWorkspaceLayout
      assistant={!canEdit ? (
        <AssistantPanel ariaLabel="AI document assistant" className="document-assistant"
          chat={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={mayEdit && editState !== "viewing"
            ? "取得编辑权后可使用 AI 助手。"
            : "您的账号暂无文档修改权限。"} />} />
      ) : (
        <DocumentAssistant
          documentId={documentId}
          historyStore={source.libraryReview ? undefined : reviewCaseChatHistory}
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
          key={`${documentId}:${editorRevision}`}
          content={initialHtml}
          editorMode={editorMode}
          modeSwitching={modeSwitching}
          modeDisabled={modeSwitching || saving || !documentReady}
          readOnly={!canEdit}
          editorRef={htmlEditorRef}
          sectionRef={editorColumnRef}
          onAiEditPreviewChange={handleAiPreviewChange}
          onModeChange={handleEditorModeChange}
          onSelectionContextChange={setEditorSelectionContext}
          onContentSnapshotChange={html => {
            setSourceExportBlocked(false);
            updateTargetHtml(html);
          }}
          onSourceExportError={() => setSourceExportBlocked(true)}
        />
      }
      isAssistantResizing={isResizing}
      loadError={documentError}
      loading={documentStatus === "loading"}
      layoutRef={layoutRef}
      layoutStyle={layoutStyle}
      resizerProps={resizerProps}
      validationStyles={targetNodeValidationStyles}
      workspaceNotice={<DocumentPersistenceNotice conflict={conflict} draftError={draftError} recovery={recoveryDraft} canRestore={canEdit}
        version={version} busy={saving || modeSwitching} onRestore={restoreLocalDraft} onDiscard={discardDraft}
        onReload={reloadLatest} onDownload={() => void downloadCurrent()} />}
      workspaceHeader={
        <>
        {modalContext}
        <EditorHeader
          canSave={canEdit && !modeSwitching && !sourceExportBlocked && !conflict}
          saving={saving}
          pdfUrl={pdfUrl ?? documentState.pdfUrl}
          title={documentTitle}
          editPresence={documentReady ? <DocumentEditPresence state={editState} editor={editingUser} onRetry={retryEditLease} /> : undefined}
          onClose={navigation.requestClose}
          onSave={() => void handleSave()}
          saveStatus={documentStatus === "ready" ? <DocumentSaveStatus dirty={isDirty} saving={saving} conflict={conflict} /> : undefined}
        />
        <DocumentLeaveDialog open={navigation.open} saving={saving} canSave={canEdit && !sourceExportBlocked && !conflict}
          pendingPreview={hasPendingPreview} draftError={draftError} exportBlocked={sourceExportBlocked}
          onCancel={navigation.cancel} onLeave={navigation.leave}
          onSaveAndLeave={() => void handleSave().then(saved => {
            if (saved) navigation.leave();
          })} />
        </>
      }
    />
  );
}
