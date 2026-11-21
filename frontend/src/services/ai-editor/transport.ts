import {
  AI_EDIT_PROTOCOL_VERSION,
  AI_MAX_CONVERSATION_CONTENT_CHARACTERS,
  AI_MAX_CONVERSATION_EXCHANGES,
  AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
  AI_SUMMARY_CHUNK_CONTENT_CHARACTERS,
  AI_TEXT_OFFSET_UNIT,
  type AiContextScope,
  type AiConversationContext,
  type AiConversationExchange,
  type AiEditOperationType,
  type AiEditProposal,
  type AiEditRequest,
  type AiEditRequestMode,
  type AiEditorContext,
  type AiInlineFormattingTagName,
  type AiLiteralFormattingTargetScope,
  type AiRetrievalChunk,
  type AiSummaryChunkDescriptor,
} from "../../editor/plugins/ai/protocol";
import type { AiEditorContextSnapshot } from "../../editor/index";
import { requestSse, type ServerSentEvent, type SseResponse } from "../../utils/sse";
import { readChatRunId } from "../../models/assistant/chat-run";

export type AiEditTransportResponse =
  | {
      kind: "summary-chunk";
      protocolVersion: typeof AI_EDIT_PROTOCOL_VERSION;
      offsetUnit: typeof AI_TEXT_OFFSET_UNIT;
      requestId: string;
      chunkIndex: number;
      totalChunks: number;
      overview: string;
      keyPoints: readonly string[];
    }
  | {
      kind: "scope-resolution";
      protocolVersion: typeof AI_EDIT_PROTOCOL_VERSION;
      offsetUnit: typeof AI_TEXT_OFFSET_UNIT;
      requestId: string;
      scope: "selection" | "document";
      summary: string;
    }
  | {
      kind: "proposal";
      protocolVersion: typeof AI_EDIT_PROTOCOL_VERSION;
      offsetUnit: typeof AI_TEXT_OFFSET_UNIT;
      requestId: string;
      proposal: unknown;
    }
  | {
      kind: "message";
      protocolVersion: typeof AI_EDIT_PROTOCOL_VERSION;
      offsetUnit: typeof AI_TEXT_OFFSET_UNIT;
      requestId: string;
      message: string;
    }
  | {
      kind: "literal-resolution";
      protocolVersion: typeof AI_EDIT_PROTOCOL_VERSION;
      offsetUnit: typeof AI_TEXT_OFFSET_UNIT;
      requestId: string;
      matchText: string;
      replacementText: string;
      summary: string;
    }
  | {
      kind: "literal-format-resolution";
      protocolVersion: typeof AI_EDIT_PROTOCOL_VERSION;
      offsetUnit: typeof AI_TEXT_OFFSET_UNIT;
      requestId: string;
      matchText: string;
      targetScope: AiLiteralFormattingTargetScope;
      addTags: readonly AiInlineFormattingTagName[];
      removeTags: readonly AiInlineFormattingTagName[];
      summary: string;
    };

export type AiEditStreamEvent =
  | { type: "progress"; requestId: string; stage: string; message: string }
  | { type: "message-delta"; requestId: string; delta: string };

export type AiEditTransportOptions = {
  signal?: AbortSignal;
  turnId?: string;
  onEvent?: (event: AiEditStreamEvent) => void;
  onRun?: (runId: string) => void;
};

export type AiEditTransport = {
  readonly label: string;
  send(
    request: AiEditRequest,
    options?: AiEditTransportOptions,
  ): Promise<AiEditTransportResponse>;
};

export type CreateAiEditRequestOptions = {
  conversationId: string;
  documentId: string;
  instruction: string;
  requestId?: string;
  requestMode?: AiEditRequestMode;
  summaryChunk?: AiSummaryChunkDescriptor;
  contextScope?: AiContextScope;
  conversation?: AiConversationContext;
};

export class AiEditTransportError extends Error {
  readonly code:
    | "invalid-response"
    | "request-mismatch"
    | "request-failed";

  constructor(
    code: AiEditTransportError["code"],
    message: string,
  ) {
    super(message);
    this.name = "AiEditTransportError";
    this.code = code;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const AI_INLINE_FORMATTING_TAG_NAMES = [
  "b",
  "i",
  "u",
  "s",
  "mark",
  "code",
  "sup",
  "sub",
] as const satisfies readonly AiInlineFormattingTagName[];

function parseInlineFormattingTags(
  value: unknown,
): AiInlineFormattingTagName[] | undefined {
  if (!Array.isArray(value) || value.length > AI_INLINE_FORMATTING_TAG_NAMES.length) {
    return undefined;
  }
  const tags = value.filter((tag): tag is AiInlineFormattingTagName => (
    typeof tag === "string" &&
    AI_INLINE_FORMATTING_TAG_NAMES.includes(tag as AiInlineFormattingTagName)
  ));
  return tags.length === value.length && new Set(tags).size === tags.length
    ? tags
    : undefined;
}

async function readHttpErrorMessage(response: Response) {
  try {
    const payload: unknown = await response.json();
    if (
      isRecord(payload) &&
      isRecord(payload.error) &&
      typeof payload.error.message === "string" &&
      payload.error.message.trim()
    ) {
      const message = payload.error.message.trim();
      const issues = payload.error.issues;
      if (Array.isArray(issues)) {
        const firstIssue = issues.find((issue) => (
          isRecord(issue) &&
          typeof issue.path === "string" &&
          typeof issue.message === "string"
        ));
        if (isRecord(firstIssue)) {
          const path = String(firstIssue.path).trim();
          const detail = String(firstIssue.message).trim();
          if (path && detail) {
            return `${message} (${path}: ${detail})`;
          }
        }
      }
      return message;
    }
  } catch {
    // Fall through to the bounded HTTP status message below.
  }
  return response.statusText || `HTTP ${response.status}`;
}

function createId(prefix: string) {
  const randomId = globalThis.crypto?.randomUUID?.();
  return `${prefix}-${
    randomId || `${Date.now()}-${Math.random().toString(16).slice(2)}`
  }`;
}

export function createAiConversationId() {
  return createId("conversation");
}

function truncateExchange(
  exchange: AiConversationExchange,
  maxCharacters: number,
): AiConversationExchange | undefined {
  if (maxCharacters < 2) {
    return undefined;
  }
  const primaryCharacters =
    exchange.instruction.length + exchange.response.length;
  if (primaryCharacters <= maxCharacters) {
    const remaining = maxCharacters - primaryCharacters;
    if (!exchange.edit || remaining === 0) {
      return {
        instruction: exchange.instruction,
        response: exchange.response,
        outcome: exchange.outcome,
      };
    }
    const beforeLength = Math.min(
      exchange.edit.before.length,
      Math.ceil(remaining / 2),
    );
    const afterLength = Math.min(
      exchange.edit.after.length,
      remaining - beforeLength,
    );
    const afterExtra = Math.min(
      remaining - beforeLength - afterLength,
      exchange.edit.after.length - afterLength,
    );
    const beforeExtra = Math.min(
      remaining - beforeLength - afterLength - afterExtra,
      exchange.edit.before.length - beforeLength,
    );
    return {
      instruction: exchange.instruction,
      response: exchange.response,
      outcome: exchange.outcome,
      edit: {
        before: exchange.edit.before.slice(0, beforeLength + beforeExtra),
        after: exchange.edit.after.slice(0, afterLength + afterExtra),
      },
    };
  }

  let instructionLength = Math.min(
    exchange.instruction.length,
    Math.max(1, Math.floor(maxCharacters / 2)),
  );
  let responseLength = Math.min(
    exchange.response.length,
    maxCharacters - instructionLength,
  );
  if (responseLength === 0 && exchange.response.length > 0) {
    instructionLength = Math.max(1, instructionLength - 1);
    responseLength = 1;
  }
  let remaining = maxCharacters - instructionLength - responseLength;
  if (remaining > 0) {
    const responseExtra = Math.min(
      remaining,
      exchange.response.length - responseLength,
    );
    responseLength += responseExtra;
    remaining -= responseExtra;
  }
  if (remaining > 0) {
    instructionLength += Math.min(
      remaining,
      exchange.instruction.length - instructionLength,
    );
  }
  return {
    instruction: exchange.instruction.slice(0, instructionLength),
    response: exchange.response.slice(0, responseLength),
    outcome: exchange.outcome,
  };
}

function countExchangeCharacters(exchange: AiConversationExchange) {
  return exchange.instruction.length +
    exchange.response.length +
    (exchange.edit?.before.length || 0) +
    (exchange.edit?.after.length || 0);
}

export function createBoundedAiConversation(
  exchanges: readonly AiConversationExchange[],
  previouslyTruncated = false,
): AiConversationContext {
  const bounded: AiConversationExchange[] = [];
  let usedCharacters = 0;
  let truncated = previouslyTruncated;

  for (let index = exchanges.length - 1; index >= 0; index -= 1) {
    if (bounded.length >= AI_MAX_CONVERSATION_EXCHANGES) {
      truncated = true;
      break;
    }
    const exchange = exchanges[index];
    const exchangeCharacters = countExchangeCharacters(exchange);
    const remaining =
      AI_MAX_CONVERSATION_CONTENT_CHARACTERS - usedCharacters;
    if (exchangeCharacters <= remaining) {
      bounded.unshift(exchange);
      usedCharacters += exchangeCharacters;
      continue;
    }
    truncated = true;
    if (!bounded.length) {
      const clipped = truncateExchange(exchange, remaining);
      if (clipped) {
        bounded.unshift(clipped);
      }
    }
    break;
  }

  return { exchanges: bounded, truncated };
}

export function createAiEditRequest(
  snapshot: AiEditorContextSnapshot,
  options: CreateAiEditRequestOptions,
): AiEditRequest {
  return {
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId: options.requestId || createId("request"),
    conversationId: options.conversationId,
    documentId: options.documentId,
    baseVersion: snapshot.baseVersion,
    instruction: options.instruction,
    ...(options.requestMode ? { requestMode: options.requestMode } : {}),
    ...(options.summaryChunk ? { summaryChunk: options.summaryChunk } : {}),
    allowedOperations: createAllowedOperations(snapshot.context),
    context: snapshot.context,
    contextScope: options.contextScope ?? "surrounding",
    conversation: options.conversation ?? {
      exchanges: [],
      truncated: false,
    },
  };
}

const AI_STRUCTURAL_INLINE_SOURCE_UNIT_TAGS = new Set([
  "p",
  "h1",
  "h2",
  "h3",
  "h4",
  "h5",
  "h6",
  "li",
  "td",
  "th",
]);

function createAllowedOperations(context: AiEditorContext): readonly AiEditOperationType[] {
  const operations = createTextOperations(context);
  return context.selection.kind !== 'math' && context.nodeCandidates?.length
    ? [...operations, 'edit_node'] : operations;
}

function createTextOperations(
  context: AiEditorContext,
): readonly AiEditOperationType[] {
  if (context.selection.kind === "math") {
    return ["set_math_latex"];
  }
  if (context.selection.kind === "text") {
    const focusTagName = context.focusNode?.kind === "element"
      ? context.focusNode.tagName?.toLowerCase()
      : undefined;
    const operations: AiEditOperationType[] = ["replace_text"];
    if (
      focusTagName &&
      AI_STRUCTURAL_INLINE_SOURCE_UNIT_TAGS.has(focusTagName)
    ) {
      operations.push("format_selection", "insert_math");
    }
    if (context.mathEditCandidates?.length) {
      operations.push("set_math_latex");
    }
    return operations;
  }
  const selectionOperation: AiEditOperationType =
    context.selection.kind === "multi_block_text"
      ? "replace_block_range"
      : context.selection.kind === "multi_text"
        ? "replace_selection"
        : "replace_text";
  const hasMathCandidates = Boolean(context.mathEditCandidates?.length);
  if (context.selection.kind === "node") {
    const operations: AiEditOperationType[] = [];
    if (context.editCandidates?.length) {
      operations.push("replace_text", "format_selection");
    }
    if (hasMathCandidates) {
      operations.push("set_math_latex");
    }
    return operations.length ? operations : [selectionOperation];
  }
  if (context.selection.kind !== "none") {
    return hasMathCandidates
      ? [selectionOperation, "set_math_latex"]
      : [selectionOperation];
  }

  const operations: AiEditOperationType[] = [];
  const hasTextCandidates = Boolean(context.editCandidates?.length);
  if (hasTextCandidates) {
    operations.push(selectionOperation, "format_selection");
  } else if (hasMathCandidates) {
    // Preserve the v1 no-selection capability set for math-only contexts.
    operations.push(selectionOperation);
  }
  if (hasMathCandidates) {
    operations.push("set_math_latex");
  }
  const hasCompleteSemanticStructure = Boolean(
    context.documentStructure?.blocks.length &&
    context.documentStructure.truncated === false,
  );
  const hasCompleteLegacyCandidates = Boolean(
    context.editCandidates?.length &&
    context.editCandidatesTruncated === false,
  );
  const hasCompleteSummaryParts = Boolean(
    context.documentSummaryParts?.length &&
    context.documentSummaryParts.every((part, index, parts) => (
      part.chunkIndex === index + 1 && part.totalChunks === parts.length
    )),
  );
  if (
    hasCompleteSemanticStructure ||
    hasCompleteLegacyCandidates ||
    hasCompleteSummaryParts
  ) {
    operations.push("upsert_summary");
  }
  return operations.length ? operations : [selectionOperation];
}

export function createProposalTransportResponse(
  requestId: string,
  proposal: AiEditProposal,
): AiEditTransportResponse {
  return {
    kind: "proposal",
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId,
    proposal,
  };
}

export function createMessageTransportResponse(
  requestId: string,
  message: string,
): AiEditTransportResponse {
  return {
    kind: "message",
    protocolVersion: AI_EDIT_PROTOCOL_VERSION,
    offsetUnit: AI_TEXT_OFFSET_UNIT,
    requestId,
    message,
  };
}

export function parseAiEditTransportResponse(
  value: unknown,
  expectedRequestId: string,
): AiEditTransportResponse {
  if (!isRecord(value)) {
    throw new AiEditTransportError(
      "invalid-response",
      "AI 服务返回了无效的响应。",
    );
  }
  if (
    value.protocolVersion !== AI_EDIT_PROTOCOL_VERSION ||
    value.offsetUnit !== AI_TEXT_OFFSET_UNIT
  ) {
    throw new AiEditTransportError(
      "invalid-response",
      "AI 服务响应的协议版本或文本偏移单位不受支持。",
    );
  }
  if (value.requestId !== expectedRequestId) {
    throw new AiEditTransportError(
      "request-mismatch",
      "AI 服务响应不属于当前请求，已忽略该响应。",
    );
  }

  if (value.kind === "proposal" && "proposal" in value) {
    return {
      kind: "proposal",
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: expectedRequestId,
      proposal: value.proposal,
    };
  }
  if (
    value.kind === "summary-chunk" &&
    Number.isInteger(value.chunkIndex) &&
    Number.isInteger(value.totalChunks) &&
    Number(value.chunkIndex) >= 1 &&
    Number(value.chunkIndex) <= Number(value.totalChunks) &&
    typeof value.overview === "string" &&
    value.overview.trim() &&
    Array.isArray(value.keyPoints) &&
    value.keyPoints.length > 0 &&
    value.keyPoints.every((point) => typeof point === "string" && point.trim())
  ) {
    return {
      kind: "summary-chunk",
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: expectedRequestId,
      chunkIndex: Number(value.chunkIndex),
      totalChunks: Number(value.totalChunks),
      overview: value.overview,
      keyPoints: [...value.keyPoints] as string[],
    };
  }
  if (
    value.kind === "scope-resolution" &&
    (value.scope === "selection" || value.scope === "document") &&
    typeof value.summary === "string" &&
    value.summary.trim()
  ) {
    return {
      kind: "scope-resolution",
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: expectedRequestId,
      scope: value.scope,
      summary: value.summary,
    };
  }
  if (
    value.kind === "message" &&
    typeof value.message === "string" &&
    value.message.trim()
  ) {
    return {
      kind: "message",
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: expectedRequestId,
      message: value.message,
    };
  }
  if (
    value.kind === "literal-resolution" &&
    typeof value.matchText === "string" &&
    value.matchText.length > 0 &&
    typeof value.replacementText === "string" &&
    typeof value.summary === "string" &&
    value.summary.trim()
  ) {
    return {
      kind: "literal-resolution",
      protocolVersion: AI_EDIT_PROTOCOL_VERSION,
      offsetUnit: AI_TEXT_OFFSET_UNIT,
      requestId: expectedRequestId,
      matchText: value.matchText,
      replacementText: value.replacementText,
      summary: value.summary,
    };
  }
  if (
    value.kind === "literal-format-resolution" &&
    typeof value.matchText === "string" &&
    value.matchText.length > 0 &&
    (value.targetScope === "matches" ||
      value.targetScope === "containing-blocks") &&
    typeof value.summary === "string" &&
    value.summary.trim()
  ) {
    const addTags = parseInlineFormattingTags(value.addTags);
    const removeTags = parseInlineFormattingTags(value.removeTags);
    if (
      addTags &&
      removeTags &&
      addTags.length + removeTags.length > 0 &&
      !addTags.some((tag) => removeTags.includes(tag)) &&
      !(addTags.includes("sup") && addTags.includes("sub"))
    ) {
      return {
        kind: "literal-format-resolution",
        protocolVersion: AI_EDIT_PROTOCOL_VERSION,
        offsetUnit: AI_TEXT_OFFSET_UNIT,
        requestId: expectedRequestId,
        matchText: value.matchText,
        targetScope: value.targetScope,
        addTags,
        removeTags,
        summary: value.summary,
      };
    }
  }
  throw new AiEditTransportError(
    "invalid-response",
    "AI 服务响应不是有效提案、精确匹配请求、精确格式定位请求或普通消息。",
  );
}

export function createAiSummaryChunkGroups(
  chunks: readonly AiRetrievalChunk[],
  targetCharacters = AI_SUMMARY_CHUNK_CONTENT_CHARACTERS,
) {
  const groups: AiRetrievalChunk[][] = [];
  let current: AiRetrievalChunk[] = [];
  let currentCharacters = 0;
  for (const chunk of chunks) {
    if (
      current.length &&
      currentCharacters + chunk.text.length > targetCharacters
    ) {
      groups.push(current);
      current = [];
      currentCharacters = 0;
    }
    current.push(chunk);
    currentCharacters += chunk.text.length;
  }
  if (current.length) groups.push(current);
  return groups;
}

export const AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS = 90_000;
export const AI_SUMMARY_MAP_CONCURRENCY = 4;

export async function mapAiSummaryChunksWithConcurrency<T, Result>(
  items: readonly T[],
  mapper: (item: T, index: number) => Promise<Result>,
  concurrency = AI_SUMMARY_MAP_CONCURRENCY,
) {
  const results = new Array<Result>(items.length);
  const workerCount = Math.min(
    items.length,
    Math.max(1, Math.floor(concurrency)),
  );
  let nextIndex = 0;
  const runWorker = async () => {
    while (nextIndex < items.length) {
      const index = nextIndex;
      nextIndex += 1;
      results[index] = await mapper(items[index]!, index);
    }
  };
  await Promise.all(
    Array.from({ length: workerCount }, () => runWorker()),
  );
  return results;
}

export function getAiSummaryChunkPromptCharacters(
  instruction: string,
  documentStructure: AiEditorContext["documentStructure"],
) {
  return JSON.stringify({
    instruction,
    summaryChunk: {
      chunkIndex: AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
      totalChunks: AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
    },
    documentStructure,
  }).length;
}

export function splitAiSummaryChunkGroup(
  chunks: readonly AiRetrievalChunk[],
): readonly [AiRetrievalChunk[], AiRetrievalChunk[]] | undefined {
  if (chunks.length < 2) return undefined;
  const targetCharacters = chunks.reduce(
    (total, chunk) => total + chunk.text.length,
    0,
  ) / 2;
  let currentCharacters = 0;
  let splitIndex = 1;
  for (; splitIndex < chunks.length; splitIndex += 1) {
    currentCharacters += chunks[splitIndex - 1].text.length;
    if (currentCharacters >= targetCharacters) break;
  }
  return [
    chunks.slice(0, splitIndex),
    chunks.slice(splitIndex),
  ];
}

async function readAiEventStream(
  events: AsyncIterable<ServerSentEvent>,
  requestId: string,
  options: AiEditTransportOptions,
): Promise<AiEditTransportResponse> {
  let messageLength = 0;
  try {
    for await (const event of events) {
      if (!["progress", "message-delta", "result", "error"].includes(event.event)) continue;
      const payload: unknown = JSON.parse(event.data);
      if (!isRecord(payload)) throw new Error("AI 事件格式无效。");
      if (payload.requestId !== requestId) {
        throw new AiEditTransportError("request-mismatch", "AI 事件与当前请求不匹配。");
      }
      if (event.event === "result") return parseAiEditTransportResponse(payload, requestId);
      if (event.event === "error") {
        throw new AiEditTransportError(
          "request-failed",
          isRecord(payload.error) && typeof payload.error.message === "string"
            ? payload.error.message.slice(0, 10_000)
            : "AI 服务处理失败。",
        );
      }
      if (event.event === "message-delta") {
        if (typeof payload.delta !== "string") throw new Error("AI 回复片段格式无效。");
        messageLength += payload.delta.length;
        if (messageLength > 100_000) throw new Error("AI 回复超过长度限制。");
        options.onEvent?.({ type: "message-delta", requestId, delta: payload.delta });
      } else {
        if (typeof payload.stage !== "string" || typeof payload.message !== "string" ||
            payload.stage.length > 100 || payload.message.length > 10_000) {
          throw new Error("AI 进度事件格式无效。");
        }
        options.onEvent?.({
          type: "progress", requestId, stage: payload.stage, message: payload.message,
        });
      }
    }
    throw new Error("AI 连接已中断，未收到完整结果，请重新发送。未应用任何修改。");
  } catch (error) {
    options.signal?.throwIfAborted();
    if (isAiEditRequestAborted(error) || error instanceof AiEditTransportError) throw error;
    throw new AiEditTransportError(
      "invalid-response",
      error instanceof Error ? error.message : "AI 事件流读取失败。",
    );
  }
}

export function createHttpAiEditTransport(endpoint: string): AiEditTransport {
  return {
    label: "AI Service (SSE)",
    async send(request, options = {}) {
      let stream: SseResponse;
      try {
        stream = await requestSse(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json",
            ...(options.turnId ? { "X-Chat-Turn-Id": options.turnId } : {}) },
          body: JSON.stringify(request),
          signal: options.signal,
        });
      } catch (error) {
        if (error instanceof DOMException && error.name === "AbortError") {
          throw error;
        }
        throw new AiEditTransportError(
          "request-failed",
          error instanceof Error ? error.message : "AI 服务请求失败。",
        );
      }

      const { response, events } = stream;
      if (!response.ok) {
        const serviceMessage = await readHttpErrorMessage(response);
        throw new AiEditTransportError(
          "request-failed",
          `AI 服务请求失败：${response.status} ${serviceMessage}`,
        );
      }

      const runId = readChatRunId(response.headers.get("X-Agent-Run-Id"));
      if (runId) options.onRun?.(runId);

      if (events) {
        return readAiEventStream(events, request.requestId, options);
      }

      let payload: unknown;
      try {
        payload = await response.json();
      } catch (error) {
        options.signal?.throwIfAborted();
        if (isAiEditRequestAborted(error)) throw error;
        throw new AiEditTransportError(
          "invalid-response",
          "AI 服务没有返回有效的 JSON。",
        );
      }
      return parseAiEditTransportResponse(payload, request.requestId);
    },
  };
}

export function isAiEditRequestAborted(error: unknown) {
  return error instanceof Error && error.name === "AbortError";
}
