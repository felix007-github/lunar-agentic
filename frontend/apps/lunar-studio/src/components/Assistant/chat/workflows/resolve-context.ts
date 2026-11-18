import {
  createAiEditRequest,
  selectAiRetrievalContextHits,
} from "../../ai/index";
import {
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
} from "../../../../editor/plugins/ai/protocol";
import { createMessage } from "../assistant-utils";
import {
  BASE_CONTEXT_OPTIONS,
  COMPLETE_DOCUMENT_CONTEXT_OPTIONS,
  SUMMARY_DOCUMENT_CONTEXT_OPTIONS,
  RETRIEVED_DOCUMENT_CONTEXT_OPTIONS,
  RETRIEVAL_CHUNK_LIMIT,
  SMART_CONTEXT_SCOPE,
  SUMMARY_COMMAND,
} from "./options";
import type { AssistantRequestRuntime } from "./types";

export async function resolveAssistantContext(
  runtime: AssistantRequestRuntime
) {
  const {
    editor,
    command,
    conversationId,
    documentId,
    turnId,
    controller,
    transport,
    retrievalTransport,
    retrievalIndexKeyRef,
    activateRequest,
    isRequestCurrent,
    onStreamEvent,
    showProgress,
    startModelProcessing,
    withModelElapsedTime,
    clearStream,
    clearInstruction,
    setRequestPhase,
    appendMessage,
  } = runtime;
  let documentSelectionOptions:
    | {
        selectionScope: "document";
      }
    | undefined =
    command === SUMMARY_COMMAND ? { selectionScope: "document" } : undefined;
  let contextResult = await editor.getAiContext({
    ...BASE_CONTEXT_OPTIONS,
    ...documentSelectionOptions,
  });
  if (!contextResult.ok) {
    appendMessage(createMessage("assistant", contextResult.message, "error"));
    return;
  }
  let requiresDocumentContext = command === SUMMARY_COMMAND;
  if (command !== SUMMARY_COMMAND) {
    const initialSelectionKind = contextResult.value.context.selection.kind;
    const resolvingDocumentNeed = initialSelectionKind === "none";
    const scopeRequest = createAiEditRequest(contextResult.value, {
      conversationId,
      documentId,
      instruction: command,
      requestMode: "scope-resolution",
      contextScope: SMART_CONTEXT_SCOPE,
    });
    activateRequest(scopeRequest.requestId);
    showProgress({
      id: "resolve-scope",
      label: "正在理解请求并生成回复",
      detail: "普通聊天直接回答，需要文档上下文或编辑时再继续处理",
    });
    startModelProcessing();
    const scopeResponse = await transport.send(scopeRequest, {
      turnId,
      signal: controller.signal,
      onEvent: onStreamEvent,
    });
    controller.signal.throwIfAborted();
    if (!isRequestCurrent(scopeRequest.requestId)) {
      return;
    }
    clearStream();
    if (scopeResponse.kind === "message") {
      appendMessage(
        createMessage("assistant", withModelElapsedTime(scopeResponse.message))
      );
      clearInstruction();
      return;
    }
    if (scopeResponse.kind !== "scope-resolution") {
      appendMessage(
        createMessage(
          "assistant",
          "AI 请求分流没有返回有效判断，未生成修改。",
          "error"
        )
      );
      return;
    }
    setRequestPhase("document");
    requiresDocumentContext = scopeResponse.scope === "document";
    showProgress({
      id: "resolve-scope",
      label: requiresDocumentContext
        ? resolvingDocumentNeed
          ? "需要读取全文"
          : "已识别为全文修改"
        : resolvingDocumentNeed
        ? "无需读取全文"
        : "已识别为选区修改",
      detail: scopeResponse.summary,
    });
    if (requiresDocumentContext) {
      documentSelectionOptions = { selectionScope: "document" };
      contextResult = await editor.getAiContext({
        ...BASE_CONTEXT_OPTIONS,
        ...documentSelectionOptions,
      });
      if (!contextResult.ok) {
        appendMessage(
          createMessage("assistant", contextResult.message, "error")
        );
        return;
      }
    }
  }
  if (
    contextResult.value.context.selection.kind === "none" &&
    requiresDocumentContext
  ) {
    if (command === SUMMARY_COMMAND) {
      showProgress({
        id: "collect-document-structure",
        label: "正在提取语义文档结构",
        detail: "识别章节、段落、列表、表格与公式",
      });
      contextResult = await editor.getAiContext({
        ...SUMMARY_DOCUMENT_CONTEXT_OPTIONS,
        ...documentSelectionOptions,
      });
    } else {
      showProgress({
        id: "inspect-document",
        label: "正在分析全文规模",
        detail: "判断是否需要混合检索",
      });
      const catalogResult = await editor.getAiRetrievalCatalog();
      if (!catalogResult.ok) {
        appendMessage(
          createMessage("assistant", catalogResult.message, "error")
        );
        return;
      }
      const catalog = catalogResult.value;
      if (
        catalog.totalCandidateCount <= AI_MAX_DOCUMENT_EDIT_CANDIDATES &&
        catalog.totalCandidateCharacters <= AI_MAX_CONTEXT_CONTENT_CHARACTERS
      ) {
        showProgress({
          id: "collect-candidates",
          label: "正在整理全文候选",
          detail: `${catalog.totalCandidateCount} 个可编辑候选`,
        });
        contextResult = await editor.getAiContext({
          ...COMPLETE_DOCUMENT_CONTEXT_OPTIONS,
          ...documentSelectionOptions,
        });
      } else {
        const indexKey = [
          documentId,
          catalog.baseVersion.generation,
          catalog.baseVersion.revision,
        ].join(":");
        if (retrievalIndexKeyRef.current !== indexKey) {
          showProgress({
            id: "index-document",
            label: "正在建立全文检索索引",
            detail: `${catalog.chunks.length} 个文本块 · BGE-M3 + Qdrant`,
          });
          const indexed = await retrievalTransport.index({
            conversationId,
            documentId,
            catalog,
            signal: controller.signal,
            onProgress: (progress) => {
              if (progress.phase === "uploading") {
                showProgress({
                  id: "index-document",
                  label: "正在分批上传全文索引",
                  detail: `${progress.completedChunks}/${progress.totalChunks} 个文本块`,
                });
              } else if (progress.phase === "indexing") {
                showProgress({
                  id: "index-document",
                  label: "正在生成向量并写入 Qdrant",
                  detail: `${progress.totalChunks} 个聚合文本块`,
                });
              }
            },
          });
          retrievalIndexKeyRef.current = indexKey;
          showProgress({
            id: "search-document",
            label: "正在检索相关段落",
            detail: `已索引 ${indexed.chunkCount} 个文本块`,
          });
        } else {
          showProgress({
            id: "search-document",
            label: "正在检索相关段落",
            detail: "复用当前文档版本的索引",
          });
        }
        const hits = await retrievalTransport.search({
          conversationId,
          documentId,
          baseVersion: catalog.baseVersion,
          instruction: command,
          limit: RETRIEVAL_CHUNK_LIMIT,
          signal: controller.signal,
        });
        if (!hits.length) {
          if (!contextResult.value.context.mathEditCandidates?.length) {
            appendMessage(
              createMessage(
                "assistant",
                "没有找到足够可信的相关段落，未生成修改。",
                "error"
              )
            );
            return;
          }
        } else {
          const contextHits = selectAiRetrievalContextHits(hits);
          showProgress({
            id: "rebuild-context",
            label: "正在重建精确编辑上下文",
            detail: `选取 ${contextHits.length}/${hits.length} 个相关文本块`,
          });
          contextResult = await editor.getAiContext({
            ...RETRIEVED_DOCUMENT_CONTEXT_OPTIONS,
            ...documentSelectionOptions,
            retrievedChunkIds: contextHits.map((hit) => hit.chunkId),
            retrievalBaseVersion: catalog.baseVersion,
          });
        }
      }
    }
    if (!contextResult.ok) {
      appendMessage(createMessage("assistant", contextResult.message, "error"));
      return;
    }
  }

  return {
    snapshot: contextResult.value,
    documentSelectionOptions,
    requiresDocumentContext,
  };
}
