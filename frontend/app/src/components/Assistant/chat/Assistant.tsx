import {
  AssistantPanel,
  type AssistantPanelView,
  type AssistantSecondaryPanel,
} from "../panel/AssistantPanel";
import type { HtmlEditorElement } from "@/components/HtmlEditor";
import type {
  AiConversationExchange,
  AiDocumentSummaryPart,
  AiEditPreviewSnapshot,
  AiEditorContextBudget,
  AiEditorContextSnapshot,
  HtmlEditorMode,
} from "@lpcp/html-editor/core";
import {
  AI_MAX_CONTEXT_CONTENT_CHARACTERS,
  AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  AI_MAX_DOCUMENT_SUMMARY_CHUNKS,
  AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
} from "@lpcp/html-editor/core";
import {
  LoadingOutlined,
  PlusOutlined,
  RobotOutlined,
  SendOutlined,
} from "@ant-design/icons";
import { Popover } from "antd";
import {
  type CSSProperties,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import {
  aiEditTransport,
  aiRetrievalTransport,
  AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS,
  AI_SUMMARY_MAP_CONCURRENCY,
  createBoundedAiConversation,
  createAiConversationId,
  createAiEditRequest,
  createAiSummaryChunkGroups,
  getAiSummaryChunkPromptCharacters,
  isAiEditRequestAborted,
  mapAiSummaryChunksWithConcurrency,
  selectAiRetrievalContextHits,
  splitAiSummaryChunkGroup,
  type AiEditTransport,
  type AiRetrievalTransport,
} from "../ai";
import "./styles.scss";
import {
  advanceAiRequestProgress,
  type AiRequestProgressStep,
} from "./ai-request-progress";
import { MathLiveContent } from "../content/MathLiveContent";

type ChatMessage = {
  id: number;
  role: "user" | "assistant";
  text: string;
  tone?: "error" | "success";
};

export type AssistantProps = {
  ariaLabel?: string;
  chatContext?: ReactNode;
  className?: string;
  defaultView?: AssistantPanelView;
  editorRef: RefObject<HtmlEditorElement | null>;
  editorMode: HtmlEditorMode;
  documentId: string;
  panelWidth?: number;
  preview: AiEditPreviewSnapshot;
  onPreviewChange: (preview: AiEditPreviewSnapshot) => void;
  onAccepted?: () => void;
  style?: CSSProperties;
  secondaryPanel?: AssistantSecondaryPanel;
  title?: ReactNode;
  tools?: readonly AssistantTool[];
  transport?: AiEditTransport;
  retrievalTransport?: AiRetrievalTransport;
};

export type AssistantTool = Readonly<{
  description?: ReactNode;
  disabled?: boolean;
  icon?: ReactNode;
  key: string;
  label: ReactNode;
  onSelect: () => Promise<void> | void;
}>;

type PendingConversationExchange = Omit<
  AiConversationExchange,
  "outcome"
>;

const SMART_CONTEXT_SCOPE = "full-document" as const;

const BASE_CONTEXT_OPTIONS = {
  nearbySiblingCount: 0,
  includeOutline: true,
  maxOutlineItems: 100,
  includeDocumentEditCandidates: false,
  includeDocumentMathCandidates: true,
  maxContentCharacters: AI_MAX_CONTEXT_CONTENT_CHARACTERS,
} as const;

const COMPLETE_DOCUMENT_CONTEXT_OPTIONS = {
  nearbySiblingCount: 0,
  includeOutline: true,
  maxOutlineItems: 100,
  includeDocumentEditCandidates: true,
  includeDocumentMathCandidates: true,
  maxDocumentEditCandidates: AI_MAX_DOCUMENT_EDIT_CANDIDATES,
  maxContentCharacters: AI_MAX_CONTEXT_CONTENT_CHARACTERS,
} as const;

const SUMMARY_DOCUMENT_CONTEXT_OPTIONS = {
  nearbySiblingCount: 0,
  includeOutline: false,
  includeDocumentEditCandidates: false,
  includeDocumentMathCandidates: false,
  includeDocumentStructure: true,
  maxDocumentStructureBlocks: AI_MAX_DOCUMENT_STRUCTURE_BLOCKS,
  maxContentCharacters: AI_MAX_CONTEXT_CONTENT_CHARACTERS,
} as const;

const RETRIEVED_DOCUMENT_CONTEXT_OPTIONS = {
  ...COMPLETE_DOCUMENT_CONTEXT_OPTIONS,
  includeOutline: true,
} as const;

const RETRIEVAL_CHUNK_LIMIT = 30;
const AI_SELECTION_RELEASE_TIMEOUT_MS = 500;
const SUMMARY_COMMAND = "Generate an English summary of the complete document. Return the title, overview, and key points in English, then insert or update the fixed summary template at the start of the editor.";

function formatCharacterCount(value: number) {
  return value >= 1_000 ? `${(value / 1_000).toFixed(1)}K` : String(value);
}

function formatElapsedTime(totalSeconds: number) {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const minutes = Math.floor(seconds / 60);
  return `${String(minutes).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

function formatLiteralPreview(value: string) {
  const normalized = value.replace(/\s+/g, " ").trim();
  return normalized.length > 60
    ? `${normalized.slice(0, 60)}…`
    : normalized;
}

let nextMessageId = 1;

function createMessage(
  role: ChatMessage["role"],
  text: string,
  tone?: ChatMessage["tone"],
): ChatMessage {
  return { id: nextMessageId++, role, text, tone };
}

function getRejectedMessage(result: { code: string; message: string }) {
  return `${result.message}（${result.code}）`;
}

export function Assistant({
  ariaLabel = "AI edit assistant",
  chatContext,
  className,
  defaultView,
  editorRef,
  editorMode,
  documentId,
  panelWidth,
  preview,
  onPreviewChange,
  onAccepted = () => undefined,
  style,
  secondaryPanel,
  title,
  tools = [],
  transport = aiEditTransport,
  retrievalTransport = aiRetrievalTransport,
}: AssistantProps) {
  const [instruction, setInstruction] = useState("");
  const [busy, setBusy] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const toolsId = useId();
  const [lastContextBudget, setLastContextBudget] =
    useState<AiEditorContextBudget>();
  const [lastCandidateStatus, setLastCandidateStatus] = useState<{
    count: number;
    truncated: boolean;
  }>();
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [requestProgress, setRequestProgress] = useState<
    readonly AiRequestProgressStep[]
  >([]);
  const [modelProcessingStartedAt, setModelProcessingStartedAt] =
    useState<number>();
  const [modelElapsedSeconds, setModelElapsedSeconds] = useState(0);
  const [conversationId] = useState(() => createAiConversationId());
  const activeRequestRef = useRef<
    { requestId: string; controller: AbortController } | undefined
  >(undefined);
  const conversationExchangesRef = useRef<AiConversationExchange[]>([]);
  const conversationTruncatedRef = useRef(false);
  const pendingConversationRef = useRef<
    PendingConversationExchange | undefined
  >(undefined);
  const previousPreviewIdRef = useRef(preview.preview?.proposalId);
  const resolvingPreviewRef = useRef(false);
  const submittingRef = useRef(false);
  const retrievalIndexKeyRef = useRef<string | undefined>(undefined);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    return () => {
      mountedRef.current = false;
      activeRequestRef.current?.controller.abort();
      activeRequestRef.current = undefined;
      submittingRef.current = false;
    };
  }, []);

  const appendMessage = useCallback((message: ChatMessage) => {
    setMessages((current) => [...current, message]);
  }, []);

  const showProgress = useCallback((step: AiRequestProgressStep) => {
    setRequestProgress((current) =>
      advanceAiRequestProgress(current, step),
    );
  }, []);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ block: "nearest" });
  }, [messages.length, preview.preview?.proposalId, requestProgress]);

  useEffect(() => {
    if (!busy || modelProcessingStartedAt === undefined) return;
    const updateElapsedTime = () => {
      setModelElapsedSeconds(
        Math.floor((Date.now() - modelProcessingStartedAt) / 1_000),
      );
    };
    updateElapsedTime();
    const timer = window.setInterval(updateElapsedTime, 1_000);
    return () => window.clearInterval(timer);
  }, [busy, modelProcessingStartedAt]);

  const appendConversationExchange = useCallback(
    (exchange: AiConversationExchange) => {
      const bounded = createBoundedAiConversation(
        [...conversationExchangesRef.current, exchange],
        conversationTruncatedRef.current,
      );
      conversationExchangesRef.current = [...bounded.exchanges];
      conversationTruncatedRef.current = bounded.truncated;
    },
    [],
  );

  useEffect(() => {
    const currentPreviewId = preview.preview?.proposalId;
    if (
      previousPreviewIdRef.current &&
      !currentPreviewId &&
      !resolvingPreviewRef.current &&
      pendingConversationRef.current
    ) {
      appendConversationExchange({
        ...pendingConversationRef.current,
        outcome: "rejected",
      });
      pendingConversationRef.current = undefined;
    }
    previousPreviewIdRef.current = currentPreviewId;
  }, [appendConversationExchange, preview.preview?.proposalId]);

  const holdCurrentSelection = useCallback(() => {
    void editorRef.current?.holdAiSelection();
  }, [editorRef]);

  const handleSubmit = useCallback(
    async (event?: FormEvent, requestedCommand?: string) => {
      event?.preventDefault();
      const command = requestedCommand?.trim() || instruction.trim();
      if (!command || busy || submittingRef.current) {
        return;
      }

      if (preview.preview) {
        appendMessage(
          createMessage(
            "assistant",
            "请先接受或拒绝当前预览，再发送下一条指令。",
            "error",
          ),
        );
        return;
      }

      appendMessage(createMessage("user", command));
      if (editorMode !== "rich") {
        appendMessage(
          createMessage(
            "assistant",
            "AI 编辑只读取已同步的 Rich 状态，请先切换到 Rich Text Editor。",
            "error",
          ),
        );
        return;
      }

      const editor = editorRef.current;
      if (!editor) {
        appendMessage(
          createMessage("assistant", "编辑器尚未就绪，请稍后重试。", "error"),
        );
        return;
      }

      submittingRef.current = true;
      setBusy(true);
      setModelProcessingStartedAt(undefined);
      setModelElapsedSeconds(0);
      setRequestProgress([
        {
          id: "read-context",
          label: "正在读取编辑器上下文",
          detail: "确认当前选区与 SourceDocument 版本",
        },
      ]);
      let modelStartedAt: number | undefined;
      const startModelProcessing = () => {
        if (modelStartedAt !== undefined) return;
        modelStartedAt = Date.now();
        setModelProcessingStartedAt(modelStartedAt);
      };
      const withModelElapsedTime = (message: string) => (
        modelStartedAt === undefined
          ? message
          : `${message}（AI 处理耗时 ${formatElapsedTime(
            (Date.now() - modelStartedAt) / 1_000,
          )}）`
      );
      const controller = new AbortController();
      const contextOperationId = `context-${Date.now()}-${Math.random()}`;
      activeRequestRef.current?.controller.abort();
      activeRequestRef.current = {
        requestId: contextOperationId,
        controller,
      };
      try {
        let documentSelectionOptions: {
          selectionScope: "document";
        } | undefined = command === SUMMARY_COMMAND
          ? { selectionScope: "document" }
          : undefined;
        let contextResult = await editor.getAiContext({
          ...BASE_CONTEXT_OPTIONS,
          ...documentSelectionOptions,
        });
        if (!contextResult.ok) {
          appendMessage(
            createMessage("assistant", contextResult.message, "error"),
          );
          return;
        }
        let requiresDocumentContext = command === SUMMARY_COMMAND;
        if (command !== SUMMARY_COMMAND) {
          const initialSelectionKind = contextResult.value.context.selection.kind;
          const resolvingDocumentNeed = initialSelectionKind === "none";
          const scopeConversation = createBoundedAiConversation(
            conversationExchangesRef.current,
            conversationTruncatedRef.current,
          );
          const scopeRequest = createAiEditRequest(contextResult.value, {
            conversationId,
            documentId,
            instruction: command,
            requestMode: "scope-resolution",
            contextScope: SMART_CONTEXT_SCOPE,
            conversation: scopeConversation,
          });
          activeRequestRef.current = {
            requestId: scopeRequest.requestId,
            controller,
          };
          showProgress({
            id: "resolve-scope",
            label: resolvingDocumentNeed
              ? "正在判断是否需要读取全文"
              : "正在判断修改作用域",
            detail: resolvingDocumentNeed
              ? "先识别指令意图，避免不必要的全文索引"
              : "确认本次指令针对当前选区还是全文",
          });
          startModelProcessing();
          const scopeResponse = await transport.send(scopeRequest, {
            signal: controller.signal,
          });
          if (
            activeRequestRef.current?.requestId !== scopeRequest.requestId
          ) {
            return;
          }
          if (scopeResponse.kind !== "scope-resolution") {
            appendMessage(
              createMessage(
                "assistant",
                scopeResponse.kind === "message"
                  ? scopeResponse.message
                  : "AI 作用域预处理没有返回有效判断，未生成修改。",
                "error",
              ),
            );
            return;
          }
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
                createMessage("assistant", contextResult.message, "error"),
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
                createMessage("assistant", catalogResult.message, "error"),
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
              contextResult = await editor.getAiContext(
                {
                  ...COMPLETE_DOCUMENT_CONTEXT_OPTIONS,
                  ...documentSelectionOptions,
                },
              );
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
                      "error",
                    ),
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
            appendMessage(
              createMessage("assistant", contextResult.message, "error"),
            );
            return;
          }
        }
        const requiresChunkedSummary = command === SUMMARY_COMMAND && (
          !contextResult.value.context.documentStructure?.blocks.length ||
          contextResult.value.context.documentStructure.truncated
        );
        setLastContextBudget(contextResult.value.context.budget);
        setLastCandidateStatus(
          contextResult.value.context.editCandidates
            ? {
                count: contextResult.value.context.editCandidates.length,
                truncated:
                  contextResult.value.context.editCandidatesTruncated ?? false,
              }
            : undefined,
        );

        const conversation = createBoundedAiConversation(
          conversationExchangesRef.current,
          conversationTruncatedRef.current,
        );
        conversationExchangesRef.current = [...conversation.exchanges];
        conversationTruncatedRef.current = conversation.truncated;

        const requestOptions = {
          conversationId,
          documentId,
          instruction: command,
          contextScope: SMART_CONTEXT_SCOPE,
          conversation,
          ...(
            contextResult.value.context.selection.kind === "none" &&
            !requiresDocumentContext
              ? { requestMode: "edit" as const }
              : {}
          ),
        } as const;
        let request: ReturnType<typeof createAiEditRequest>;
        let response: Awaited<ReturnType<AiEditTransport["send"]>>;
        if (requiresChunkedSummary) {
          showProgress({
            id: "plan-summary-chunks",
            label: "正在规划大文档摘要",
            detail: "按阅读顺序切分完整语义结构",
          });
          const catalogResult = await editor.getAiRetrievalCatalog();
          if (!catalogResult.ok) {
            appendMessage(
              createMessage("assistant", catalogResult.message, "error"),
            );
            return;
          }
          const chunkGroups = createAiSummaryChunkGroups(
            catalogResult.value.chunks,
          );
          if (!chunkGroups.length) {
            appendMessage(
              createMessage(
                "assistant",
                "当前文档没有可用于摘要的正文内容。",
                "error",
              ),
            );
            return;
          }
          if (chunkGroups.length > AI_MAX_DOCUMENT_SUMMARY_CHUNKS) {
            appendMessage(
              createMessage(
                "assistant",
                `全文需要 ${chunkGroups.length} 个摘要分块，超过当前 ${AI_MAX_DOCUMENT_SUMMARY_CHUNKS} 块的安全上限。`,
                "error",
              ),
            );
            return;
          }

          const plannedChunkContexts: AiEditorContextSnapshot[] = [];
          for (let index = 0; index < chunkGroups.length;) {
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
              appendMessage(
                createMessage("assistant", chunkContext.message, "error"),
              );
              return;
            }
            if (
              !chunkContext.value.context.documentStructure?.blocks.length ||
              chunkContext.value.context.documentStructure.truncated
            ) {
              appendMessage(
                createMessage(
                  "assistant",
                  `第 ${index + 1} 个摘要分块仍超出 100K 上下文预算，未生成不完整摘要。`,
                  "error",
                ),
              );
              return;
            }
            const promptCharacters = getAiSummaryChunkPromptCharacters(
              command,
              chunkContext.value.context.documentStructure,
            );
            if (promptCharacters > AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS) {
              const splitGroups = splitAiSummaryChunkGroup(chunkGroups[index]);
              if (!splitGroups) {
                appendMessage(
                  createMessage(
                    "assistant",
                    `第 ${index + 1} 个最小语义分块的实际 Prompt 仍超过 ${formatCharacterCount(AI_MAX_SUMMARY_CHUNK_PROMPT_CHARACTERS)} 字符。`,
                    "error",
                  ),
                );
                return;
              }
              chunkGroups.splice(index, 1, ...splitGroups);
              if (chunkGroups.length > AI_MAX_DOCUMENT_SUMMARY_CHUNKS) {
                appendMessage(
                  createMessage(
                    "assistant",
                    `按实际 Prompt 大小拆分后需要 ${chunkGroups.length} 块，超过当前 ${AI_MAX_DOCUMENT_SUMMARY_CHUNKS} 块的安全上限。`,
                    "error",
                  ),
                );
                return;
              }
              continue;
            }
            plannedChunkContexts[index] = chunkContext.value;
            index += 1;
          }

          const summaryMapOperationId = `summary-map-${Date.now()}-${Math.random()}`;
          activeRequestRef.current = {
            requestId: summaryMapOperationId,
            controller,
          };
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
                let chunkResponse: Awaited<
                  ReturnType<AiEditTransport["send"]>
                >;
                try {
                  chunkResponse = await transport.send(chunkRequest, {
                    signal: controller.signal,
                  });
                } catch (error) {
                  if (isAiEditRequestAborted(error)) {
                    throw error;
                  }
                  throw new Error(
                    `第 ${chunkNumber}/${chunkGroups.length} 个文档分块摘要失败：${
                      error instanceof Error ? error.message : "未知错误"
                    }`,
                  );
                }
                if (
                  activeRequestRef.current?.controller !== controller ||
                  controller.signal.aborted
                ) {
                  throw new DOMException(
                    "The request was aborted.",
                    "AbortError",
                  );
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
                    `第 ${chunkNumber}/${chunkGroups.length} 个摘要分块没有返回有效结果。`,
                  );
                }
                completedChunkCount += 1;
                showProgress({
                  id: "summarize-document-chunk",
                  label: `已完成文档分块 ${completedChunkCount}/${chunkGroups.length}`,
                  detail: completedChunkCount === chunkGroups.length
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
              },
            );
          } catch (error) {
            controller.abort();
            throw error;
          }

          const summaryPartCharacters = summaryParts.reduce(
            (total, part) => total + part.overview.length +
              part.keyPoints.reduce(
                (subtotal, point) => subtotal + point.length,
                0,
              ),
            0,
          );
          if (summaryPartCharacters > AI_MAX_CONTEXT_CONTENT_CHARACTERS) {
            appendMessage(
              createMessage(
                "assistant",
                "分块摘要结果超过最终归并预算，未生成不完整摘要。",
                "error",
              ),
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
          setLastContextBudget(reduceContext.context.budget);
          showProgress({
            id: "reduce-document-summary",
            label: "正在合并全文摘要",
            detail: `综合 ${summaryParts.length} 个有序分块`,
          });
          request = createAiEditRequest(reduceContext, {
            ...requestOptions,
            requestMode: "summary-reduce",
          });
          activeRequestRef.current = {
            requestId: request.requestId,
            controller,
          };
          response = await transport.send(request, {
            signal: controller.signal,
          });
        } else {
          request = createAiEditRequest(contextResult.value, requestOptions);
          activeRequestRef.current = {
            requestId: request.requestId,
            controller,
          };
          showProgress({
            id: "generate-proposal",
            label: "正在等待 AI 响应",
            detail: "请求上下文已准备完成",
          });
          startModelProcessing();
          response = await transport.send(request, {
            signal: controller.signal,
          });
        }
        if (activeRequestRef.current?.requestId !== request.requestId) {
          return;
        }
        if (
          response.kind === "literal-resolution" ||
          response.kind === "literal-format-resolution"
        ) {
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
            appendMessage(
              createMessage("assistant", literalContext.message, "error"),
            );
            return;
          }
          const literalCandidateCount =
            literalContext.value.context.editCandidates?.length ?? 0;
          setLastContextBudget(literalContext.value.context.budget);
          setLastCandidateStatus({
            count: literalCandidateCount,
            truncated:
              literalContext.value.context.editCandidatesTruncated ?? false,
          });
          if (literalCandidateCount === 0) {
            appendMessage(
              createMessage(
                "assistant",
                `全文可编辑内容中没有找到精确文本“${formatLiteralPreview(literalResolution.matchText)}”。`,
                "error",
              ),
            );
            return;
          }
          if (
            controller.signal.aborted ||
            activeRequestRef.current?.requestId !== request.requestId
          ) {
            return;
          }
          request = createAiEditRequest(literalContext.value, {
            ...requestOptions,
            requestId: request.requestId,
          });
          showProgress({
            id: "generate-proposal",
            label: "正在生成完整修改提案",
            detail: `已定位 ${literalCandidateCount} 个可信候选`,
          });
          response = await transport.send(request, {
            signal: controller.signal,
          });
          if (activeRequestRef.current?.requestId !== request.requestId) {
            return;
          }
          if (
            response.kind === "literal-resolution" ||
            response.kind === "literal-format-resolution"
          ) {
            appendMessage(
              createMessage(
                "assistant",
                "精确匹配上下文仍超出安全限制，未生成不完整修改。",
                "error",
              ),
            );
            return;
          }
        }
        if (response.kind === "message") {
          appendMessage(
            createMessage(
              "assistant",
              withModelElapsedTime(response.message),
            ),
          );
          appendConversationExchange({
            instruction: command,
            response: response.message,
            outcome: "message",
          });
          setInstruction("");
          return;
        }
        if (response.kind === "summary-chunk") {
          appendMessage(
            createMessage(
              "assistant",
              "最终摘要阶段意外返回了分块结果，未生成修改。",
              "error",
            ),
          );
          return;
        }
        if (response.kind === "scope-resolution") {
          appendMessage(
            createMessage(
              "assistant",
              "正式编辑阶段意外返回了作用域判断，未生成修改。",
              "error",
            ),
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
          request.requestId,
        );
        if (result.kind === "rejected") {
          appendMessage(
            createMessage("assistant", getRejectedMessage(result), "error"),
          );
          return;
        }

        onPreviewChange({ preview: result.preview, stale: false });
        pendingConversationRef.current = {
          instruction: command,
          response: result.preview.summary,
          ...(result.preview.changes.length
            ? {
                edit: {
                  before: result.preview.changes
                    .map((change) => change.before)
                    .join("\n"),
                  after: result.preview.changes
                    .map((change) => change.after)
                    .join("\n"),
                },
              }
            : {}),
        };
        appendMessage(
          createMessage(
            "assistant",
            withModelElapsedTime(`${result.preview.summary}${
              result.preview.changes.length > 1
                ? `（共 ${result.preview.changes.length} 处）`
                : ""
            }。请检查编辑器中的标记，再选择接受或拒绝。`),
          ),
        );
        setInstruction("");
      } catch (error) {
        if (isAiEditRequestAborted(error)) {
          return;
        }
        appendMessage(
          createMessage(
            "assistant",
            withModelElapsedTime(
              error instanceof Error ? error.message : "创建 AI 预览失败。",
            ),
            "error",
          ),
        );
      } finally {
        try {
          await Promise.race([
            editor.releaseAiSelection().catch(() => false),
            new Promise<boolean>((resolve) => {
              window.setTimeout(
                () => resolve(false),
                AI_SELECTION_RELEASE_TIMEOUT_MS,
              );
            }),
          ]);
        } finally {
          if (
            !activeRequestRef.current ||
            activeRequestRef.current.controller === controller
          ) {
            activeRequestRef.current = undefined;
            submittingRef.current = false;
            if (mountedRef.current) {
              setBusy(false);
              setRequestProgress([]);
            }
          }
        }
      }
    },
    [
      appendMessage,
      appendConversationExchange,
      busy,
      conversationId,
      documentId,
      editorMode,
      editorRef,
      instruction,
      onPreviewChange,
      preview.preview,
      retrievalTransport,
      showProgress,
      transport,
    ],
  );

  const handleAccept = useCallback(async () => {
    const editor = editorRef.current;
    if (!editor || busy || preview.stale) {
      return;
    }
    setBusy(true);
    resolvingPreviewRef.current = true;
    try {
      const result = await editor.acceptAiEditPreview();
      if (result.kind === "accepted") {
        const pendingConversation = pendingConversationRef.current;
        if (pendingConversation) {
          appendConversationExchange({
            ...pendingConversation,
            outcome: "accepted",
          });
          pendingConversationRef.current = undefined;
        }
        onPreviewChange({ stale: false });
        appendMessage(
          createMessage(
            "assistant",
            "修改已写入编辑器和 SourceDocument。",
            "success",
          ),
        );
        onAccepted();
      } else if (result.kind === "rejected") {
        appendMessage(
          createMessage("assistant", getRejectedMessage(result), "error"),
        );
      } else {
        appendMessage(
          createMessage("assistant", "当前没有可接受的 AI 预览。", "error"),
        );
      }
    } finally {
      resolvingPreviewRef.current = false;
      setBusy(false);
    }
  }, [
    appendMessage,
    appendConversationExchange,
    busy,
    editorRef,
    onAccepted,
    onPreviewChange,
    preview.stale,
  ]);

  const handleReject = useCallback(async () => {
    const editor = editorRef.current;
    if (!editor || busy) {
      return;
    }
    setBusy(true);
    resolvingPreviewRef.current = true;
    try {
      const result = await editor.rejectAiEditPreview();
      const pendingConversation = pendingConversationRef.current;
      if (pendingConversation && result.kind === "discarded") {
        appendConversationExchange({
          ...pendingConversation,
          outcome: "rejected",
        });
        pendingConversationRef.current = undefined;
      }
      onPreviewChange({ stale: false });
      appendMessage(
        createMessage(
          "assistant",
          result.kind === "discarded"
            ? "已拒绝这次修改，文档没有变化。"
            : "预览已清理。",
        ),
      );
    } finally {
      resolvingPreviewRef.current = false;
      setBusy(false);
    }
  }, [
    appendConversationExchange,
    appendMessage,
    busy,
    editorRef,
    onPreviewChange,
  ]);

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void handleSubmit();
    }
  };

  const handleRevealChange = useCallback(
    (operationId: string) => {
      if (preview.stale) {
        return;
      }
      void editorRef.current?.revealAiEditPreviewChange(operationId);
    },
    [editorRef, preview.stale],
  );

  const handleChangeKeyDown = (
    event: KeyboardEvent<HTMLDivElement>,
    operationId: string,
  ) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      handleRevealChange(operationId);
    }
  };

  const activePreview = preview.preview;
  const activeProgress = requestProgress.at(-1);

  return (
    <AssistantPanel
      ariaLabel={ariaLabel}
      className={`ai-edit-assistant${className ? ` ${className}` : ""}`}
      style={
        panelWidth === undefined
          ? style
          : { ...style, width: panelWidth, flexBasis: panelWidth }
      }
      defaultView={defaultView}
      secondaryPanel={secondaryPanel}
      title={title}
      chat={
        <>
      <div className="ai-edit-assistant__messages" aria-live="polite">
        {messages.map((message) => (
          <div
            className={`ai-edit-assistant__message ai-edit-assistant__message--${
              message.role
            }${
              message.tone ? ` ai-edit-assistant__message--${message.tone}` : ""
            }`}
            key={message.id}
          >
            <MathLiveContent text={message.text} />
          </div>
        ))}

        {requestProgress.length ? (
          <section
            className="ai-edit-assistant__progress"
            data-testid="ai-editor-progress"
            aria-label="AI 请求处理进度"
          >
            <div className="ai-edit-assistant__progress-heading" role="status">
              <span className="ai-edit-assistant__progress-spinner" />
              <strong>AI 正在处理</strong>
              {modelProcessingStartedAt !== undefined ? (
                <time className="ai-edit-assistant__progress-elapsed">
                  AI 处理 {formatElapsedTime(modelElapsedSeconds)}
                </time>
              ) : null}
            </div>
            {activeProgress?.totalItems ? (
              <div className="ai-edit-assistant__progress-meter">
                <progress
                  aria-label="文档分块摘要进度"
                  max={activeProgress.totalItems}
                  value={activeProgress.completedItems || 0}
                />
                <span>
                  {activeProgress.completedItems || 0}/{activeProgress.totalItems}
                </span>
              </div>
            ) : null}
            <ol>
              {requestProgress.map((step, index) => {
                const active = index === requestProgress.length - 1;
                return (
                  <li
                    className={
                      active
                        ? "ai-edit-assistant__progress-step ai-edit-assistant__progress-step--active"
                        : "ai-edit-assistant__progress-step ai-edit-assistant__progress-step--complete"
                    }
                    data-testid={`ai-editor-progress-${step.id}`}
                    key={step.id}
                  >
                    <span className="ai-edit-assistant__progress-marker">
                      {active ? "" : "✓"}
                    </span>
                    <span>
                      {step.label}
                      {step.detail ? <small>{step.detail}</small> : null}
                    </span>
                  </li>
                );
              })}
            </ol>
            <p>
              AI 计时包含请求排队、网络传输和模型处理等待；不展示模型内部推理内容。
            </p>
          </section>
        ) : null}

        {activePreview ? (
          <section
            className="ai-edit-assistant__preview"
            data-testid="ai-editor-preview"
          >
            <div className="ai-edit-assistant__preview-title">
              <strong>
                待确认修改
                {activePreview.changes.length > 1
                  ? `（共 ${activePreview.changes.length} 处）`
                  : ""}
              </strong>
              <code>
                v{activePreview.baseVersion.generation}.
                {activePreview.baseVersion.revision}
              </code>
            </div>
            {activePreview.changes.map((change, index) => (
              <div
                className="ai-edit-assistant__change"
                key={change.operationId}
                role="button"
                tabIndex={preview.stale ? -1 : 0}
                aria-disabled={preview.stale}
                aria-label={`定位到第 ${index + 1} 个修改位置 ${change.sourceKey}`}
                title="点击定位到编辑器中的修改位置"
                data-testid={`ai-editor-change-${change.operationId}`}
                onClick={() => handleRevealChange(change.operationId)}
                onKeyDown={(event) =>
                  handleChangeKeyDown(event, change.operationId)
                }
              >
                <span className="ai-edit-assistant__change-label">
                  修改位置 {index + 1}
                </span>
                <code>{change.sourceKey}</code>
                <span className="ai-edit-assistant__change-jump">点击定位</span>
              </div>
            ))}
            {preview.stale ? (
              <p
                className="ai-edit-assistant__stale"
                data-testid="ai-editor-preview-stale"
              >
                预览后文档已变化，这个提案已过期。请拒绝后重新发送指令。
              </p>
            ) : null}
            <div className="ai-edit-assistant__preview-actions">
              <button
                data-testid="ai-editor-reject"
                type="button"
                onClick={() => void handleReject()}
                disabled={busy}
              >
                拒绝
              </button>
              <button
                className="ai-edit-assistant__accept"
                data-testid="ai-editor-accept"
                type="button"
                onClick={() => void handleAccept()}
                disabled={busy || preview.stale}
              >
                接受修改
              </button>
            </div>
          </section>
        ) : null}
        <div ref={messagesEndRef} aria-hidden="true" />
      </div>

      <form className="ai-edit-assistant__composer" onSubmit={handleSubmit}>
        {lastContextBudget || lastCandidateStatus ? (
          <div className="ai-edit-assistant__context-controls">
            {lastContextBudget ? (
              <span
                className={
                  lastContextBudget.truncated
                    ? "ai-edit-assistant__context-budget ai-edit-assistant__context-budget--truncated"
                    : "ai-edit-assistant__context-budget"
                }
                title="不包含必须保持精确的选中文本"
              >
                上下文 {formatCharacterCount(
                  lastContextBudget.usedContentCharacters,
                )}
                /{formatCharacterCount(lastContextBudget.maxContentCharacters)}
                {lastContextBudget.truncated ? " · 已裁剪" : ""}
              </span>
            ) : null}
            {lastCandidateStatus ? (
              <span
                className={
                  lastCandidateStatus.truncated
                    ? "ai-edit-assistant__context-budget ai-edit-assistant__context-budget--truncated"
                    : "ai-edit-assistant__context-budget"
                }
              >
                全文候选 {lastCandidateStatus.count}
                {lastCandidateStatus.truncated ? " · 已裁剪" : ""}
              </span>
            ) : null}
          </div>
        ) : null}
        <div className="ai-edit-assistant__input-shell">
          {chatContext ? (
            <div className="ai-edit-assistant__input-context">
              {chatContext}
            </div>
          ) : null}
          <textarea
            data-testid="ai-editor-instruction"
            value={instruction}
            onChange={(event) => setInstruction(event.target.value)}
            onKeyDown={handleKeyDown}
            onFocus={holdCurrentSelection}
            placeholder="Ask a question..."
            rows={3}
            disabled={busy || Boolean(activePreview)}
          />
          <div className="ai-edit-assistant__composer-actions">
            <Popover
              arrow={false}
              classNames={{ root: "ai-edit-assistant__tools-popover" }}
              content={
                <div
                  id={toolsId}
                  className="ai-edit-assistant__tools"
                  role="menu"
                  aria-label="Assistant tools"
                >
                  <button
                    type="button"
                    role="menuitem"
                    data-testid="ai-editor-generate-summary"
                    onClick={() => {
                      setToolsOpen(false);
                      void handleSubmit(undefined, SUMMARY_COMMAND);
                    }}
                    disabled={busy || Boolean(activePreview)}
                  >
                    <RobotOutlined />
                    <span>
                      <strong>Document summary</strong>
                      <small>Generate or update the full-document summary.</small>
                    </span>
                  </button>
                  {tools.map((tool) => (
                    <button
                      type="button"
                      role="menuitem"
                      key={tool.key}
                      disabled={
                        busy || Boolean(activePreview) || tool.disabled
                      }
                      onClick={() => {
                        setToolsOpen(false);
                        void tool.onSelect();
                      }}
                    >
                      {tool.icon}
                      <span>
                        <strong>{tool.label}</strong>
                        {tool.description ? (
                          <small>{tool.description}</small>
                        ) : null}
                      </span>
                    </button>
                  ))}
                </div>
              }
              destroyOnHidden
              open={toolsOpen}
              placement="topLeft"
              trigger="click"
              onOpenChange={setToolsOpen}
            >
              <button
                type="button"
                className="ai-edit-assistant__quick-action"
                aria-label="Open assistant tools"
                aria-controls={toolsId}
                aria-expanded={toolsOpen}
              >
                <PlusOutlined />
              </button>
            </Popover>
            <button
              className="ai-edit-assistant__send"
              type="submit"
              aria-label={busy ? "Generating preview" : "Send"}
              title="发送（Enter）"
              disabled={busy || Boolean(activePreview) || !instruction.trim()}
            >
              {busy ? <LoadingOutlined spin /> : <SendOutlined />}
            </button>
          </div>
        </div>
      </form>
        </>
      }
    />
  );
}
