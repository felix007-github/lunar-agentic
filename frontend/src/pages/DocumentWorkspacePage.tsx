import { canEditDocuments } from "@/auth/types";
import { useAuth } from "@/auth/useAuth";
import { AssistantPanel, useAssistantState } from "@/components/assistant";
import PageLoading from "@/components/common/loading/PageLoading";
import { UiButton } from "@/components/common/UiButton";
import type { HtmlEditorElement } from "@/components/editor/HtmlEditor";
import { LibraryMaterialPreview } from "@/components/library/LibraryMaterialPreview";
import { readContractCitationLink, readRiskCitationLink, resolveContractCitation, type ContractCitation } from "@/models/contract-citation";
import {
  getPrivateHtmlDocumentId,
  hasReviewableHtml,
  isLibraryItemId,
} from "@/models/library-review";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import { htmlDocumentChatHistory } from "@/services/chat-history-api";
import { documentEditLeaseUrl, DocumentEditLeaseLost, DocumentEditPermissionDenied } from "@/services/document-edit-lease";
import { libraryApi } from "@/services/library-api";
import { risksApi } from "@/services/risks-api";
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
import { useDocument, type HtmlDocumentSource } from "../hooks/editor/useDocument";
import { EditorWorkspaceLayout } from "../layouts/EditorWorkspaceLayout";
import { useAssistantPanelResize } from "../hooks/editor/useAssistantPanelResize";
import { useAmendmentValidation } from "../hooks/editor/useAmendmentValidation";
import { useTargetValidationStyles } from "../hooks/editor/useTargetValidationStyles";
import { useDocumentNavigation } from "../hooks/editor/useDocumentNavigation";
import { useDocumentEditLease } from "../hooks/editor/useDocumentEditLease";
import { useRevealContractCitation } from "../hooks/editor/useRevealContractCitation";

const STALE_RISK_CITATION = "资料版本已变化，请返回 Dashboard 刷新后查看。";
const UNAVAILABLE_RISK_CITATION = "无法核验这条原文依据，请返回 Dashboard 后重试。";
const STALE_PDF_CHAT_CITATION = "无法核验这条 PDF 引用的资料版本，请返回 Assistant 重新提问。";
const STALE_HTML_CHAT_CITATION = "原文已更新或这条历史引用未记录 HTML 版本，无法准确定位。请返回 Assistant 重新提问。";

type RiskCitation = { version: string; issue?: string };
type CitationResolution = { citation?: ContractCitation; issue?: string };

function riskCitationIssue(riskCitation: RiskCitation | undefined, documentVersion: string | undefined) {
  if (!riskCitation) return;
  return riskCitation.issue ?? (documentVersion !== riskCitation.version ? STALE_RISK_CITATION : undefined);
}

function citationVersionIssue(citation: ContractCitation | undefined, risk: RiskCitation | undefined,
  version: string | undefined, fileType: string) {
  const isPdf = fileType === "application/pdf";
  if (risk) {
    const wrongFormat = citation && isPdf !== (citation.page !== undefined);
    return riskCitationIssue(risk, version) ?? (wrongFormat ? UNAVAILABLE_RISK_CITATION : undefined);
  }
  if (!citation) return;
  if (isPdf || citation.page !== undefined) {
    if (!isPdf || !citation.pdfVersion || citation.pdfVersion !== version) return STALE_PDF_CHAT_CITATION;
  } else if (fileType === "text/html" && (!citation.htmlVersion || citation.htmlVersion !== version)) {
    return STALE_HTML_CHAT_CITATION;
  }
}

function CitationNotice({ issue, risk }: Readonly<{ issue?: string; risk?: RiskCitation }>) {
  if (!issue) return null;
  return <Alert type="warning" showIcon message={issue} action={risk
    ? <Link to="/">返回 Dashboard</Link> : <Link to="/assistant">返回 Assistant</Link>} />;
}

export default function DocumentWorkspacePage() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { hash, state } = useLocation();
  const reference = useMemo(() => readRiskCitationLink(hash) ?? readContractCitationLink(hash), [hash]);
  const riskReference = reference && "evidenceId" in reference ? reference : undefined;
  // Older tabs may have been redirected from the ID cited by Assistant.
  const originalItemId: unknown = state?.contractCitationItemId;
  const citationItemId = reference && id && isLibraryItemId(id)
    ? !riskReference && typeof originalItemId === "string" && isLibraryItemId(originalItemId) ? originalItemId : id
    : undefined;
  const [resolved, setResolved] = useState<CitationResolution & { hash: string; itemId: string }>();
  const resolution = resolved?.hash === hash && resolved.itemId === citationItemId ? resolved : undefined;
  const riskCitation = riskReference ? { version: riskReference.version, issue: resolution?.issue } : undefined;
  useEffect(() => {
    if (!reference || !citationItemId) return;
    const controller = new AbortController();
    const signal = sessionRequestSignal(controller.signal);
    const itemId = citationItemId;
    async function resolveRisk(evidenceId: string, version: string): Promise<CitationResolution> {
      if (!evidenceId || evidenceId.length > 128 || !version || version.length > 128) {
        return { issue: UNAVAILABLE_RISK_CITATION };
      }
      const result = await risksApi.evidence(itemId, evidenceId, version, signal);
      if (!result.success) return { issue: result.status === 409 ? STALE_RISK_CITATION : UNAVAILABLE_RISK_CITATION };
      const { data } = result;
      if (!data || data.version !== version) return { issue: STALE_RISK_CITATION };
      if (typeof data.quote !== "string" || !data.quote.trim()) return { issue: UNAVAILABLE_RISK_CITATION };
      const page = data.page ?? undefined;
      if (page !== undefined && (!Number.isSafeInteger(page) || page < 1)) return { issue: UNAVAILABLE_RISK_CITATION };
      return { citation: { quote: data.quote, section: data.section, location: data.location, page, relatedQuotes: [] } };
    }

    const result = "evidenceId" in reference
      ? resolveRisk(reference.evidenceId, reference.version)
      : resolveContractCitation(reference, itemId, signal).then(citation => ({ citation }));
    void result.then(resolution => {
      if (!signal.aborted) setResolved({ hash, itemId, ...resolution });
    }).catch(() => {
      if (!signal.aborted && riskReference) setResolved({ hash, itemId, issue: UNAVAILABLE_RISK_CITATION });
    });
    return () => controller.abort();
  }, [citationItemId, hash, reference, riskReference]);
  const closeDocument = useCallback(() => {
    window.close();
    window.setTimeout(() => {
      if (!window.closed) void navigate(riskReference ? "/" : "/files-center", { replace: true });
    }, 0);
  }, [navigate, riskReference]);

  if (id && isLibraryItemId(id)) {
    return <LibraryWorkspace key={id} itemId={id} onClose={closeDocument}
      contractCitation={resolution?.citation} citationPreview={citationItemId !== undefined} riskCitation={riskCitation} />;
  }
  return <HtmlDocumentWorkspace key={id} source={{ htmlDocumentId: id }} onClose={closeDocument} />;
}

function LibraryWorkspace({ itemId, onClose, contractCitation, citationPreview, riskCitation }: Readonly<{
  itemId: string;
  onClose: () => void;
  contractCitation?: ContractCitation;
  citationPreview: boolean;
  riskCitation?: RiskCitation;
}>) {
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

    async function openDocument() {
      const result = await libraryApi.item(itemId, signal);
      if (signal.aborted) return;
      if (!result.success || !result.data) throw new Error(result.message || "无法读取资料。");

      openedEditableItem.current = result.data.item.canEdit;
      setDetail(result.data);
      setError(undefined);
    }

    void openDocument().catch((failure: unknown) => {
      if (!signal.aborted) {
        setError(failure instanceof Error ? failure.message : "无法打开文档。");
      }
    });
    return () => controller.abort();
  }, [itemId, mayEdit]);

  if (error) {
    return <Alert type="error" showIcon message="无法打开文档" description={error}
      action={<Link to="/files-center" replace>返回资料库</Link>} />;
  }
  if (!detail) return <PageLoading text="正在打开文档…" />;
  const privateDocumentId = getPrivateHtmlDocumentId(detail.item);
  if (privateDocumentId) {
    return <HtmlDocumentWorkspace source={{ htmlDocumentId: privateDocumentId }} onClose={onClose}
      contractCitation={contractCitation} citationPreview={citationPreview} riskCitation={riskCitation} />;
  }
  if (detail.item.canEdit && hasReviewableHtml(detail.item)) {
    return <HtmlDocumentWorkspace source={{ libraryDocument: detail }} onClose={onClose}
      contractCitation={contractCitation} citationPreview={citationPreview} riskCitation={riskCitation} />;
  }
  return <LibraryReadOnlyWorkspace detail={detail} onClose={onClose}
    contractCitation={contractCitation} citationPreview={citationPreview} riskCitation={riskCitation} />;
}

function LibraryReadOnlyWorkspace({ detail, onClose, contractCitation, citationPreview, riskCitation }: Readonly<{
  detail: LibraryItemContent;
  onClose: () => void;
  contractCitation?: ContractCitation;
  citationPreview: boolean;
  riskCitation?: RiskCitation;
}>) {
  const url = !citationPreview && hasReviewableHtml(detail.item)
    ? documentEditLeaseUrl(detail.item.id, true) : undefined;
  const lease = useDocumentEditLease(url, false);
  const isPdf = detail.item.fileType === "application/pdf";
  const version = isPdf ? detail.item.pdfVersion : detail.item.htmlVersion;
  const citationIssue = citationVersionIssue(contractCitation, riskCitation, version, detail.item.fileType);
  return <LibraryMaterialPreview detail={detail} onClose={onClose} contractCitation={citationIssue ? undefined : contractCitation}
    workspaceNotice={<CitationNotice issue={citationIssue} risk={riskCitation} />}
    editPresence={lease.editor ? <DocumentEditPresence state="locked" editor={lease.editor} /> : undefined} />;
}

function HtmlDocumentWorkspace({ source, onClose, contractCitation, citationPreview = false, riskCitation }: Readonly<{
  source: HtmlDocumentSource;
  onClose: () => void;
  contractCitation?: ContractCitation;
  citationPreview?: boolean;
  riskCitation?: RiskCitation;
}>) {
  const { user, revalidate } = useAuth();
  const mayEdit = canEditDocuments(user);
  const [editRequested, setEditRequested] = useState(false);
  const readingCitation = citationPreview && !editRequested;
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
  const citationIssue = documentReady ? citationVersionIssue(contractCitation, riskCitation, version, "text/html") : riskCitation?.issue;
  const canLocate = documentReady && editorMode === "rich" && !isDirty && !conflict && !citationIssue;
  useRevealContractCitation(htmlEditorRef, canLocate ? contractCitation : undefined, editorRevision);
  const leaseUrl = documentReady && !readingCitation
    ? documentEditLeaseUrl(documentId, Boolean(source.libraryDocument)) : undefined;
  const { state: editState, editor: editingUser, currentLeaseId, releaseBeforeClose, retry: retryEditLease } =
    useDocumentEditLease(leaseUrl, mayEdit && !readingCitation, prepareToEdit, revalidate);
  const canEdit = documentReady && mayEdit && !readingCitation && editState === "editing";
  const {
    hasPendingPreview,
    onPreviewChange: handleAiPreviewChange,
    preview: aiPreview,
    resetPreview: resetAiPreview,
  } = useAssistantState();
  const navigation = useDocumentNavigation({
    shouldBlock: isDirty || hasPendingPreview || saving || sourceExportBlocked,
    flushDraft,
    onClose: async () => {
      await releaseBeforeClose();
      onClose();
    },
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
          chat={<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={readingCitation && mayEdit
            ? "选择“编辑原文”后可使用 AI 助手。"
            : mayEdit && editState !== "viewing"
              ? "取得编辑权后可使用 AI 助手。"
              : "您的账号暂无文档修改权限。"} />} />
      ) : (
        <DocumentAssistant
          documentId={documentId}
          historyStore={source.libraryDocument ? undefined : htmlDocumentChatHistory}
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
            if (readingCitation) return;
            setSourceExportBlocked(false);
            updateTargetHtml(html);
          }}
          onSourceExportError={() => { if (!readingCitation) setSourceExportBlocked(true); }}
        />
      }
      isAssistantResizing={isResizing}
      loadError={documentError}
      loading={documentStatus === "loading"}
      layoutRef={layoutRef}
      layoutStyle={layoutStyle}
      resizerProps={resizerProps}
      validationStyles={targetNodeValidationStyles}
      workspaceNotice={<>
        <CitationNotice issue={citationIssue} risk={riskCitation} />
        {!readingCitation && <DocumentPersistenceNotice conflict={conflict} draftError={draftError} recovery={recoveryDraft} canRestore={canEdit}
          version={version} busy={saving || modeSwitching} onRestore={restoreLocalDraft} onDiscard={discardDraft}
          onReload={reloadLatest} onDownload={() => void downloadCurrent()} />}
      </>}
      workspaceHeader={
        <>
        {modalContext}
        <EditorHeader
          canSave={canEdit && !modeSwitching && !sourceExportBlocked && !conflict}
          saving={saving}
          title={documentTitle}
          editPresence={documentReady && (readingCitation ? <>
            <DocumentEditPresence state="viewing" />
            {mayEdit && <UiButton plain size="min" onPress={() => setEditRequested(true)}>编辑原文</UiButton>}
          </> : <DocumentEditPresence state={editState} editor={editingUser} onRetry={retryEditLease} />)}
          onClose={navigation.requestClose}
          onSave={() => void handleSave()}
          saveStatus={documentStatus === "ready" && !readingCitation
            ? <DocumentSaveStatus dirty={isDirty} saving={saving} conflict={conflict} /> : undefined}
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
