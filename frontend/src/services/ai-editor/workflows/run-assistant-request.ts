import { createAiEditRequest, type AiEditTransport } from "../index";
import { createMessage, getRejectedMessage } from "../../../models/assistant/assistant-utils";
import { SMART_CONTEXT_SCOPE, SUMMARY_COMMAND } from "./options";
import { resolveAssistantContext } from "./resolve-context";
import { resolveLiteral } from "./resolve-literal";
import { summarizeDocument } from "./summarize-document";
import type { AssistantRequestRuntime } from "./types";

export async function runAssistantRequest(runtime: AssistantRequestRuntime) {
  const {
    editor,
    command,
    conversationId,
    documentId,
    turnId,
    controller,
    transport,
    activateRequest,
    isRequestCurrent,
    isMounted,
    onStreamEvent,
    showProgress,
    startModelProcessing,
    withModelElapsedTime,
    clearStream,
    clearInstruction,
    appendMessage,
    updateContext,
    onPreviewChange,
  } = runtime;
  const resolved = await resolveAssistantContext(runtime);
  if (!resolved) return;
  const { snapshot, documentSelectionOptions, requiresDocumentContext } =
    resolved;
  const requiresChunkedSummary =
    command === SUMMARY_COMMAND &&
    (!snapshot.context.documentStructure?.blocks.length ||
      snapshot.context.documentStructure.truncated);
  updateContext(snapshot);
  const requestOptions = {
    conversationId,
    documentId,
    instruction: command,
    contextScope: SMART_CONTEXT_SCOPE,
    ...(snapshot.context.selection.kind === "none" && !requiresDocumentContext
      ? { requestMode: "edit" as const }
      : {}),
  } as const;
  let request: ReturnType<typeof createAiEditRequest>;
  let response: Awaited<ReturnType<AiEditTransport["send"]>>;
  if (requiresChunkedSummary) {
    const summary = await summarizeDocument(runtime, requestOptions);
    if (!summary) return;
    ({ request, response } = summary);
  } else {
    request = createAiEditRequest(snapshot, requestOptions);
    activateRequest(request.requestId);
    showProgress({
      id: "generate-proposal",
      label: "正在等待 AI 响应",
      detail: "请求上下文已准备完成",
    });
    startModelProcessing();
    response = await transport.send(request, {
      turnId,
      signal: controller.signal,
      onEvent: onStreamEvent,
    });
  }
  controller.signal.throwIfAborted();
  clearStream();
  if (!isRequestCurrent(request.requestId)) return;
  if (
    response.kind === "literal-resolution" ||
    response.kind === "literal-format-resolution"
  ) {
    const literal = await resolveLiteral(
      runtime,
      request,
      response,
      requestOptions,
      documentSelectionOptions
    );
    if (!literal) return;
    ({ request, response } = literal);
  }
  if (response.kind === "message") {
    appendMessage(
      createMessage("assistant", withModelElapsedTime(response.message))
    );
    clearInstruction();
    return;
  }
  if (response.kind === "summary-chunk") {
    appendMessage(
      createMessage(
        "assistant",
        "最终摘要阶段意外返回了分块结果，未生成修改。",
        "error"
      )
    );
    return;
  }
  if (response.kind === "scope-resolution") {
    appendMessage(
      createMessage(
        "assistant",
        "正式编辑阶段意外返回了作用域判断，未生成修改。",
        "error"
      )
    );
    return;
  }

  showProgress({
    id: "validate-preview",
    label: "正在校验提案并生成预览",
    detail: "核对版本、源码位置和预期文本",
  });
  const result = await editor.previewAiEditProposal(
    response.proposal,
    request.requestId
  );
  controller.signal.throwIfAborted();
  if (!isMounted() || !isRequestCurrent(request.requestId)) return;
  if (result.kind === "rejected") {
    appendMessage(
      createMessage("assistant", getRejectedMessage(result), "error")
    );
    return;
  }

  onPreviewChange(result.preview);
  const proposalMessage = createMessage(
    "assistant",
    withModelElapsedTime(
      `${result.preview.summary}${
        result.preview.changes.length > 1
          ? `（共 ${result.preview.changes.length} 处）`
          : ""
      }。请检查编辑器中的标记，再选择接受或拒绝。`
    ),
    undefined,
    { status: "pending", metadata: { proposalId: result.preview.proposalId } }
  );
  appendMessage(proposalMessage);
  clearInstruction();
}
