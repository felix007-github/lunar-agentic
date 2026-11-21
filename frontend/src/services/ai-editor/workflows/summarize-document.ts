import type {
  AiDocumentSummaryPart,
  AiEditorContextSnapshot,
} from "../../../editor/index";
import {
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
} from "../../../editor/plugins/ai/protocol";
import {
  AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS,
  AI_SUMMARY_MAP_CONCURRENCY,
  createAiEditRequest,
  createAiSummaryChunkGroups,
  getAiSummaryChunkPromptCharacters,
  isAiEditRequestAborted,
  mapAiSummaryChunksWithConcurrency,
  splitAiSummaryChunkGroup,
  type AiEditTransport,
} from "../index";
import { createMessage, formatCharacterCount } from "../../../models/assistant/assistant-utils";
import { SUMMARY_DOCUMENT_CONTEXT_OPTIONS } from "./options";
import type { AssistantRequestOptions, AssistantRequestRuntime } from "./types";

export async function summarizeDocument(
  runtime: AssistantRequestRuntime,
  requestOptions: AssistantRequestOptions
) {
  const {
    editor,
    command,
    turnId,
    controller,
    transport,
    activateRequest,
    isActive,
    onStreamEvent,
    showProgress,
    startModelProcessing,
    appendMessage,
    updateBudget,
  } = runtime;
  showProgress({
    id: "plan-summary-chunks",
    label: "正在规划大文档摘要",
    detail: "按阅读顺序切分完整语义结构",
  });
  const catalogResult = await editor.getAiRetrievalCatalog();
  if (!catalogResult.ok) {
    appendMessage(createMessage("assistant", catalogResult.message, "error"));
    return;
  }
  const chunkGroups = createAiSummaryChunkGroups(catalogResult.value.chunks);
  if (!chunkGroups.length) {
    appendMessage(
      createMessage("assistant", "当前文档没有可用于摘要的正文内容。", "error")
    );
    return;
  }
  if (chunkGroups.length > AI_MAX_DOCUMENT_SUMMARY_CHUNKS) {
    appendMessage(
      createMessage(
        "assistant",
        `全文需要 ${chunkGroups.length} 个摘要分块，超过当前 ${AI_MAX_DOCUMENT_SUMMARY_CHUNKS} 块的安全上限。`,
        "error"
      )
    );
    return;
  }

  const plannedChunkContexts: AiEditorContextSnapshot[] = [];
  for (let index = 0; index < chunkGroups.length; ) {
    showProgress({
      id: "plan-summary-chunks",
      label: "正在校验大文档分块",
      detail: `检查第 ${index + 1}/${chunkGroups.length} 块的实际 Prompt 大小`,
    });
    const chunkContext = await editor.getAiContext({
      ...SUMMARY_DOCUMENT_CONTEXT_OPTIONS,
      selectionScope: "document",
      retrievedChunkIds: chunkGroups[index].map((chunk) => chunk.chunkId),
      retrievalBaseVersion: catalogResult.value.baseVersion,
    });
    if (!chunkContext.ok) {
      appendMessage(createMessage("assistant", chunkContext.message, "error"));
      return;
    }
    if (
      !chunkContext.value.context.documentStructure?.blocks.length ||
      chunkContext.value.context.documentStructure.truncated
    ) {
      appendMessage(
        createMessage(
          "assistant",
          `第 ${
            index + 1
          } 个摘要分块仍超出 100K 上下文预算，未生成不完整摘要。`,
          "error"
        )
      );
      return;
    }
    const promptCharacters = getAiSummaryChunkPromptCharacters(
      command,
      chunkContext.value.context.documentStructure
    );
    if (promptCharacters > AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS) {
      const splitGroups = splitAiSummaryChunkGroup(chunkGroups[index]);
      if (!splitGroups) {
        appendMessage(
          createMessage(
            "assistant",
            `第 ${
              index + 1
            } 个最小语义分块的实际 Prompt 仍超过 ${formatCharacterCount(
              AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS
            )} 字符。`,
            "error"
          )
        );
        return;
      }
      chunkGroups.splice(index, 1, ...splitGroups);
      if (chunkGroups.length > AI_MAX_DOCUMENT_SUMMARY_CHUNKS) {
        appendMessage(
          createMessage(
            "assistant",
            `按实际 Prompt 大小拆分后需要 ${chunkGroups.length} 块，超过当前 ${AI_MAX_DOCUMENT_SUMMARY_CHUNKS} 块的安全上限。`,
            "error"
          )
        );
        return;
      }
      continue;
    }
    plannedChunkContexts[index] = chunkContext.value;
    index += 1;
  }

  const summaryMapOperationId = `summary-map-${Date.now()}-${Math.random()}`;
  activateRequest(summaryMapOperationId);
  let completedChunkCount = 0;
  showProgress({
    id: "summarize-document-chunk",
    label: "正在并行理解文档分块",
    detail: `最多 ${AI_SUMMARY_MAP_CONCURRENCY} 个并发请求 · 保留章节、列表、表格与公式关系`,
    completedItems: 0,
    totalItems: chunkGroups.length,
  });
  startModelProcessing();
  let summaryParts: AiDocumentSummaryPart[];
  try {
    summaryParts = await mapAiSummaryChunksWithConcurrency(
      plannedChunkContexts,
      async (chunkContext, index) => {
        const chunkNumber = index + 1;
        const chunkRequest = createAiEditRequest(chunkContext, {
          ...requestOptions,
          requestMode: "summary-chunk",
          summaryChunk: {
            chunkIndex: chunkNumber,
            totalChunks: chunkGroups.length,
          },
        });
        let chunkResponse: Awaited<ReturnType<AiEditTransport["send"]>>;
        try {
          chunkResponse = await transport.send(chunkRequest, {
            turnId,
            signal: controller.signal,
          });
        } catch (error) {
          if (isAiEditRequestAborted(error)) {
            throw error;
          }
          throw new Error(
            `第 ${chunkNumber}/${chunkGroups.length} 个文档分块摘要失败：${
              error instanceof Error ? error.message : "未知错误"
            }`
          );
        }
        if (!isActive() || controller.signal.aborted) {
          throw new DOMException("The request was aborted.", "AbortError");
        }
        if (chunkResponse.kind === "message") {
          throw new Error(chunkResponse.message);
        }
        if (
          chunkResponse.kind !== "summary-chunk" ||
          chunkResponse.chunkIndex !== chunkNumber ||
          chunkResponse.totalChunks !== chunkGroups.length
        ) {
          throw new Error(
            `第 ${chunkNumber}/${chunkGroups.length} 个摘要分块没有返回有效结果。`
          );
        }
        completedChunkCount += 1;
        showProgress({
          id: "summarize-document-chunk",
          label: `已完成文档分块 ${completedChunkCount}/${chunkGroups.length}`,
          detail:
            completedChunkCount === chunkGroups.length
              ? "所有分块已完成，准备合并全文摘要"
              : `最多 ${AI_SUMMARY_MAP_CONCURRENCY} 个并发请求正在运行`,
          completedItems: completedChunkCount,
          totalItems: chunkGroups.length,
        });
        return {
          chunkIndex: chunkResponse.chunkIndex,
          totalChunks: chunkResponse.totalChunks,
          overview: chunkResponse.overview,
          keyPoints: [...chunkResponse.keyPoints],
        };
      }
    );
  } catch (error) {
    controller.abort();
    throw error;
  }

  const summaryPartCharacters = summaryParts.reduce(
    (total, part) =>
      total +
      part.overview.length +
      part.keyPoints.reduce((subtotal, point) => subtotal + point.length, 0),
    0
  );
  if (summaryPartCharacters > AI_MAX_CONTEXT_CONTENT_CHARACTERS) {
    appendMessage(
      createMessage(
        "assistant",
        "分块摘要结果超过最终归并预算，未生成不完整摘要。",
        "error"
      )
    );
    return;
  }
  const reduceContext = {
    baseVersion: catalogResult.value.baseVersion,
    context: {
      selection: { kind: "none" as const },
      documentSummaryParts: summaryParts,
      budget: {
        maxContentCharacters: AI_MAX_CONTEXT_CONTENT_CHARACTERS,
        usedContentCharacters: summaryPartCharacters,
        truncated: false,
        omittedNearbyNodeCount: 0,
        truncatedSourceKeys: [],
      },
    },
  };
  updateBudget(reduceContext.context.budget);
  showProgress({
    id: "reduce-document-summary",
    label: "正在合并全文摘要",
    detail: `综合 ${summaryParts.length} 个有序分块`,
  });
  const request = createAiEditRequest(reduceContext, {
    ...requestOptions,
    requestMode: "summary-reduce",
  });
  activateRequest(request.requestId);
  const response = await transport.send(request, {
    turnId,
    signal: controller.signal,
    onEvent: onStreamEvent,
  });
  return { request, response };
}
