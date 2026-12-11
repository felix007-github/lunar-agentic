import { useAuth } from "@/auth/useAuth";
import { sanitizeHtml } from "@/editor/runtime/utils/html-handler";
import { DocumentDraftSession, type DocumentDraft } from "@/models/document-drafts";
import { currentSessionVersion } from "@/services/authenticated-fetch.mjs";
import { DocumentEditLeaseLost, DocumentEditPermissionDenied } from "@/services/document-edit-lease";
import { getFileDownloadUrl, getTaskDetail, updateReviewCaseHtml } from "@/services/documents-api";
import { libraryApi } from "@/services/library-api";
import type { LibraryItemContent } from "@/types/library";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

type DocumentState = Readonly<{
  documentId: string;
  // Restores/reloads replace the input. Ordinary edits keep the undo stack.
  editorRevision: number;
  initialHtml: string;
  error?: string;
  pdfUrl?: string;
  sourceHtml: string;
  status: "error" | "loading" | "ready";
  targetHtml: string;
  title: string;
  version: string;
}>;

type LoadedDocument = DocumentState & Readonly<{ scope: string; savedHtml: string }>;

export type ReviewDocumentSource = Readonly<
  { reviewCaseId?: string; libraryReview?: never } |
  { reviewCaseId?: never; libraryReview: LibraryItemContent }
>;

const DRAFT_ERROR = "浏览器无法保存本地草稿，请先下载当前 HTML，避免丢失修改。";
const RELOAD_DRAFT_ERROR = "无法保留本机草稿，请先下载当前修改后再重试。";

export function useDocument({ reviewCaseId, libraryReview }: ReviewDocumentSource) {
  const { user } = useAuth();
  const userId = user?.id;
  const documentId = libraryReview?.item.id ?? reviewCaseId ?? "";
  const identity = `${libraryReview ? "library" : "review"}:${documentId}`;
  const scope = JSON.stringify([userId ?? "", identity]);
  const drafts = useMemo(() => userId && documentId
    ? new DocumentDraftSession(userId, identity) : undefined, [userId, documentId, identity]);
  const [loadedDocument, setLoadedDocument] = useState<LoadedDocument>();
  const documentRef = useRef<LoadedDocument | undefined>(undefined);
  const loadSequence = useRef(0);
  const savePending = useRef(false);
  const [recoveryDraft, setRecoveryDraft] = useState<DocumentDraft>();
  const offeredDraft = useRef<DocumentDraft | undefined>(undefined);
  const restoredDraft = useRef<DocumentDraft | undefined>(undefined);
  const [draftError, setDraftError] = useState<string>();
  const [conflict, setConflict] = useState(false);

  const publish = useCallback((next: LoadedDocument) => {
    documentRef.current = next;
    setLoadedDocument(next);
  }, []);

  const flushDraft = useCallback((quiet = false) => {
    const current = documentRef.current;
    if (!drafts || !current || current.scope !== scope || current.status !== "ready") return true;
    try {
      if (current.targetHtml !== current.savedHtml) drafts.write(current.targetHtml, current.version);
      else if (offeredDraft.current?.key !== drafts.key) drafts.clearOwned();
      if (!quiet) setDraftError(undefined);
      return true;
    } catch {
      if (!quiet) setDraftError(DRAFT_ERROR);
      return false;
    }
  }, [drafts, scope]);

  const loadDocument = useCallback(async (initial = false, signal?: AbortSignal) => {
    if (!documentId || !userId) return;
    const sequence = ++loadSequence.current;
    const sessionVersion = currentSessionVersion();
    let html: string;
    let version: string | undefined;
    let title: string;
    let pdfUrl: string | undefined;
    if (libraryReview) {
      const response = initial ? undefined : await libraryApi.item(documentId, signal);
      const detail = initial ? libraryReview : response?.success ? response.data : undefined;
      if (!detail) throw new Error(response?.message || "无法读取资料。");
      if (typeof detail.content !== "string") throw new Error("资料缺少完整 HTML 正文，请刷新后重试。");
      html = detail.content;
      version = detail.item.htmlVersion;
      title = detail.item.title || detail.item.filename || "Document Review";
      const pdf = detail.item.files?.find(file => file.fileType === "application/pdf");
      pdfUrl = pdf ? libraryApi.pdfPreviewUrl(pdf.id) : undefined;
    } else {
      const response = await getTaskDetail(documentId, signal);
      if (!response.success || !response.data) throw new Error(response.message || "无法读取文档。");
      const detail = response.data;
      html = detail.html;
      version = detail.html_version;
      title = detail.display_name || detail.html_filename || "Document Review";
      pdfUrl = detail.pdf_file_id ? getFileDownloadUrl(detail.pdf_file_id) : undefined;
    }
    signal?.throwIfAborted();
    if (sequence !== loadSequence.current || sessionVersion !== currentSessionVersion()) return;
    if (!version || typeof html !== "string") throw new Error("文档缺少保存版本，请刷新后重试。");
    const current = documentRef.current;
    // Export callbacks may arrive while the GET is pending. Preserve the latest
    // accepted content immediately before replacing the mounted editor.
    if (!initial && current?.scope === scope && current.targetHtml !== current.savedHtml && !flushDraft()) {
      throw new Error(RELOAD_DRAFT_ERROR);
    }
    // Match the editor's initial accepted source, without normalizing untouched
    // markup or marking security/navigation cleanup as a user edit.
    html = sanitizeHtml(html);
    const revision = (documentRef.current?.editorRevision ?? 0) + 1;
    publish({ documentId, scope, editorRevision: revision, initialHtml: html, savedHtml: html,
      targetHtml: html, pdfUrl, sourceHtml: "", status: "ready", title, version });
    restoredDraft.current = undefined;
    setConflict(false);
    try {
      offeredDraft.current = drafts?.latest(html);
      // A reload may offer this editor's own last draft. Freeze that snapshot
      // under its old key while subsequent edits use a fresh writer key.
      if (drafts && offeredDraft.current?.key === drafts.key) drafts.rotateWriter();
      setRecoveryDraft(offeredDraft.current);
      setDraftError(undefined);
    } catch { setDraftError(DRAFT_ERROR); }
  }, [documentId, userId, libraryReview, drafts, publish, scope, flushDraft]);

  useEffect(() => {
    let active = true;
    void loadDocument(true).catch((failure: unknown) => {
      if (!active) return;
      publish({ documentId, scope, editorRevision: 0, initialHtml: "", savedHtml: "", targetHtml: "",
        error: failure instanceof Error ? failure.message : "无法读取文档。",
        sourceHtml: "", status: "error", title: "Document Review", version: "" });
    });
    return () => {
      active = false;
      loadSequence.current += 1;
      flushDraft(true);
    };
  }, [documentId, scope, loadDocument, publish, flushDraft]);

  const document: DocumentState = loadedDocument?.scope === scope ? loadedDocument : {
    documentId, editorRevision: 0, initialHtml: "", sourceHtml: "", targetHtml: "", version: "",
    status: documentId ? "loading" : "error", title: "Loading document…",
    error: documentId ? undefined : "Missing review case id.",
  };
  const isDirty = Boolean(loadedDocument?.scope === scope && loadedDocument.targetHtml !== loadedDocument.savedHtml);

  useEffect(() => {
    const timer = window.setTimeout(() => flushDraft(), 350);
    return () => window.clearTimeout(timer);
  }, [document.targetHtml, document.version, flushDraft]);

  useEffect(() => {
    const flush = () => flushDraft(true);
    window.addEventListener("pagehide", flush);
    window.addEventListener("beforeunload", flush);
    return () => {
      window.removeEventListener("pagehide", flush);
      window.removeEventListener("beforeunload", flush);
    };
  }, [flushDraft]);

  const updateTargetHtml = useCallback((targetHtml: string) => {
    const current = documentRef.current;
    if (!current || current.scope !== scope || current.status !== "ready" || current.targetHtml === targetHtml) return;
    publish({ ...current, targetHtml });
  }, [publish, scope]);

  const saveTargetHtml = useCallback(async (targetHtml: string, leaseId?: string) => {
    const current = documentRef.current;
    if (!current || current.scope !== scope || current.status !== "ready" || savePending.current) {
      throw new Error("文档尚未就绪或正在保存。");
    }
    updateTargetHtml(targetHtml);
    const draftWritten = flushDraft();
    const sessionVersion = currentSessionVersion();
    const sequence = loadSequence.current;
    savePending.current = true;
    try {
      const response = libraryReview
        ? await libraryApi.saveReviewHtml(documentId, targetHtml, current.version, undefined, leaseId)
        : await updateReviewCaseHtml(documentId, targetHtml, current.version, leaseId);
      const latest = documentRef.current;
      if (sessionVersion !== currentSessionVersion() || latest?.scope !== scope ||
        latest.editorRevision !== current.editorRevision || sequence !== loadSequence.current) {
        throw new DOMException("文档或账号状态已变化。", "AbortError");
      }
      if (!response.success || !response.data) {
        if (response.status === 403) throw new DocumentEditPermissionDenied();
        if (response.status === 423) throw new DocumentEditLeaseLost();
        if (response.status === 409) setConflict(true);
        throw new Error(response.status === 409
          ? `文档已在其他窗口更新，${draftWritten ? "本次修改已保留为本地草稿。" : "本机草稿保存失败，当前修改仍保留在编辑器中。"}请下载当前修改，再载入最新版本核对。`
          : response.message || "保存失败，本地修改已保留。");
      }
      const saved = response.data;
      const responseHtml = "item" in saved ? saved.content : saved.html;
      const version = "item" in saved ? saved.item.htmlVersion : saved.html_version;
      if (typeof responseHtml !== "string" || !version) throw new Error("保存响应缺少文档版本，请重新载入文档核对。");
      const html = sanitizeHtml(responseHtml);
      const stillAtSubmitted = latest.targetHtml === targetHtml;
      publish({ ...latest, savedHtml: html, version,
        targetHtml: stillAtSubmitted ? html : latest.targetHtml,
        initialHtml: stillAtSubmitted && html !== targetHtml ? html : latest.initialHtml,
        editorRevision: stillAtSubmitted && html !== targetHtml ? latest.editorRevision + 1 : latest.editorRevision });
      setConflict(false);
      try {
        if (restoredDraft.current) drafts?.removeExact(restoredDraft.current);
        restoredDraft.current = undefined;
      } catch { setDraftError(DRAFT_ERROR); }
      flushDraft();
    } finally { savePending.current = false; }
  }, [documentId, drafts, flushDraft, libraryReview, publish, scope, updateTargetHtml]);

  const restoreDraft = useCallback(() => {
    const current = documentRef.current;
    if (!recoveryDraft || !current || current.scope !== scope) return;
    restoredDraft.current = recoveryDraft;
    publish({ ...current, initialHtml: recoveryDraft.html, targetHtml: recoveryDraft.html,
      version: recoveryDraft.baseVersion, editorRevision: current.editorRevision + 1 });
    setConflict(recoveryDraft.baseVersion !== current.version);
    offeredDraft.current = undefined;
    setRecoveryDraft(undefined);
    try {
      // First make our own durable copy. Never discard the recovery snapshot
      // when storage is full or unavailable.
      drafts?.write(recoveryDraft.html, recoveryDraft.baseVersion);
      if (drafts && recoveryDraft.key !== drafts.key) drafts.removeExact(recoveryDraft);
    } catch { setDraftError(DRAFT_ERROR); }
  }, [drafts, publish, recoveryDraft, scope]);

  const discardDraft = useCallback(() => {
    try {
      if (recoveryDraft) drafts?.removeExact(recoveryDraft);
      offeredDraft.current = undefined;
      setRecoveryDraft(undefined);
    } catch { setDraftError(DRAFT_ERROR); }
  }, [drafts, recoveryDraft]);

  const reloadDocument = useCallback(async (signal?: AbortSignal) => {
    const current = documentRef.current;
    if (current?.scope === scope && current.targetHtml !== current.savedHtml && !flushDraft()) {
      throw new Error(RELOAD_DRAFT_ERROR);
    }
    await loadDocument(false, signal);
  }, [flushDraft, loadDocument, scope]);

  const prepareToEdit = useCallback(async (version: string, signal: AbortSignal) => {
    if (documentRef.current?.version !== version) await reloadDocument(signal);
    if (documentRef.current?.scope !== scope || documentRef.current.version !== version) {
      throw new Error("无法确认当前正文版本。");
    }
  }, [reloadDocument, scope]);

  const ready = loadedDocument?.scope === scope && document.status === "ready";
  return { canSave: document.status === "ready", document, isDirty, conflict: ready && conflict,
    recoveryDraft: ready ? recoveryDraft : undefined, draftError: ready ? draftError : undefined,
    saveTargetHtml, updateTargetHtml, restoreDraft, discardDraft, reloadDocument, prepareToEdit,
    flushDraft } as const;
}
