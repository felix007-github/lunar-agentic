import { createAiEditRequest, type AiEditTransport } from "../index";
import { createMessage, formatLiteralPreview } from "../../../models/assistant/assistant-utils";
import { RETRIEVED_DOCUMENT_CONTEXT_OPTIONS } from "./options";
import type { AssistantRequestOptions, AssistantRequestRuntime } from "./types";

type EditResponse = Awaited<ReturnType<AiEditTransport["send"]>>;
export async function resolveLiteral(
  runtime: AssistantRequestRuntime,
  request: ReturnType<typeof createAiEditRequest>,
  response: Extract<
    EditResponse,
    { kind: "literal-resolution" | "literal-format-resolution" }
  >,
  requestOptions: AssistantRequestOptions,
  documentSelectionOptions: { selectionScope: "document" } | undefined
) {
  const {
    editor,
    turnId,
    controller,
    transport,
    isRequestCurrent,
    onStreamEvent,
    showProgress,
    clearStream,
    appendMessage,
    updateContext,
    activateRequest,
  } = runtime;
  const literalResolution = response;
  showProgress({
    id: "rebuild-context",
    label: "正在定位全部精确匹配",
    detail: `全文搜索“${formatLiteralPreview(literalResolution.matchText)}”`,
  });
  const literalContext = await editor.getAiContext({
    ...RETRIEVED_DOCUMENT_CONTEXT_OPTIONS,
    ...documentSelectionOptions,
    includeOutline: false,
    ...(literalResolution.kind === "literal-resolution"
      ? {
          literalReplacement: {
            matchText: literalResolution.matchText,
            replacementText: literalResolution.replacementText,
          },
        }
      : {
          literalFormatting: {
            matchText: literalResolution.matchText,
            targetScope: literalResolution.targetScope,
            addTags: literalResolution.addTags,
            removeTags: literalResolution.removeTags,
          },
        }),
    retrievalBaseVersion: request.baseVersion,
  });
  if (!literalContext.ok) {
    appendMessage(createMessage("assistant", literalContext.message, "error"));
    return;
  }
  const literalCandidateCount =
    literalContext.value.context.editCandidates?.length ?? 0;
  updateContext(literalContext.value, true);
  if (literalCandidateCount === 0) {
    appendMessage(
      createMessage(
        "assistant",
        `全文可编辑内容中没有找到精确文本“${formatLiteralPreview(
          literalResolution.matchText
        )}”。`,
        "error"
      )
    );
    return;
  }
  if (controller.signal.aborted || !isRequestCurrent(request.requestId)) {
    return;
  }
  request = createAiEditRequest(literalContext.value, { ...requestOptions });
  activateRequest(request.requestId);
  showProgress({
    id: "generate-proposal",
    label: "正在生成完整修改提案",
    detail: `已定位 ${literalCandidateCount} 个可信候选`,
  });
  const finalResponse = await transport.send(request, {
    turnId,
    signal: controller.signal,
    onEvent: onStreamEvent,
  });
  controller.signal.throwIfAborted();
  clearStream();
  if (!isRequestCurrent(request.requestId)) {
    return;
  }
  if (
    finalResponse.kind === "literal-resolution" ||
    finalResponse.kind === "literal-format-resolution"
  ) {
    appendMessage(
      createMessage(
        "assistant",
        "精确匹配上下文仍超出安全限制，未生成不完整修改。",
        "error"
      )
    );
    return;
  }
  return { request, response: finalResponse };
}
