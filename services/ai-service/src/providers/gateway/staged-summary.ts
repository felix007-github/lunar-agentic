import type { ChatModelClient } from "../../llm/chat-model-client.js";
import {
  type ModelOutput,
  parseStagedDocumentSummaryOutput,
} from "../../llm/model-output.js";
import {
  createInvalidStagedSummaryRepairMessages,
  createStagedSummaryRepairMessages,
  createSummaryChunkMessages,
  createSummaryReduceMessages,
} from "../../llm/prompt.js";
import type {
  AiEditRequest,
  AiProviderResult,
} from "../../protocol/lunar-ai-edit-v1.js";
import { AiProviderOutputError } from "../provider.js";
import {
  createDocumentSummaryProposal,
  summaryContainsHan,
} from "./model-output-policy.js";

export async function handleStagedSummaryRequest(
  client: ChatModelClient,
  request: AiEditRequest,
  signal: AbortSignal,
): Promise<AiProviderResult> {
  const response = await client.complete({
    messages: request.requestMode === "summary-chunk"
      ? createSummaryChunkMessages(request)
      : createSummaryReduceMessages(request),
    signal,
  });
  let result: Extract<ModelOutput, { kind: "document_summary" }>;
  try {
    result = parseStagedDocumentSummaryOutput(response.content);
  } catch (error) {
    if (!(error instanceof AiProviderOutputError)) {
      throw error;
    }
    const repairedResponse = await client.complete({
      messages: createInvalidStagedSummaryRepairMessages(
        request,
        response.content,
      ),
      signal,
    });
    try {
      result = parseStagedDocumentSummaryOutput(repairedResponse.content);
    } catch (repairError) {
      if (!(repairError instanceof AiProviderOutputError)) {
        throw repairError;
      }
      return {
        kind: "message",
        message: request.requestMode === "summary-chunk"
          ? `第 ${request.summaryChunk!.chunkIndex}/${request.summaryChunk!.totalChunks} 个文档分块没有返回有效摘要，请重试。`
          : "最终摘要归并没有返回有效结果，请重试。",
      };
    }
  }
  if (summaryContainsHan(result)) {
    const repairedResponse = await client.complete({
      messages: createStagedSummaryRepairMessages(request, result),
      signal,
    });
    try {
      result = parseStagedDocumentSummaryOutput(repairedResponse.content);
    } catch (error) {
      if (!(error instanceof AiProviderOutputError)) {
        throw error;
      }
      return {
        kind: "message",
        message: "模型没有返回符合要求的英文摘要，本次未生成修改。",
      };
    }
    if (summaryContainsHan(result)) {
      return {
        kind: "message",
        message: "模型没有返回符合要求的英文摘要，本次未生成修改。",
      };
    }
  }
  if (request.requestMode === "summary-chunk") {
    const chunk = request.summaryChunk!;
    return {
      kind: "summary-chunk",
      chunkIndex: chunk.chunkIndex,
      totalChunks: chunk.totalChunks,
      overview: result.overview,
      keyPoints: [...result.keyPoints],
    };
  }
  return createDocumentSummaryProposal(request, result);
}
