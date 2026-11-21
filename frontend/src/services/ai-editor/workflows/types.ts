import type { HtmlEditorElement } from "@/components/editor/HtmlEditor";
import type {
  AiEditPreview,
  AiEditorContextBudget,
  AiEditorContextSnapshot,
} from "../../../editor/index";
import type {
  AiEditStreamEvent,
  AiEditTransport,
  AiRetrievalTransport,
  createAiEditRequest,
} from "../index";
import type { AiRequestProgressStep } from "../../../models/assistant/ai-request-progress";
import type { ChatMessage } from "../../../models/assistant/chat-history";

export type AssistantRequestOptions = Parameters<typeof createAiEditRequest>[1];
export type AssistantRequestRuntime = {
  editor: HtmlEditorElement;
  command: string;
  conversationId: string;
  documentId: string;
  turnId?: string;
  controller: AbortController;
  transport: AiEditTransport;
  retrievalTransport: AiRetrievalTransport;
  retrievalIndexKeyRef: { current: string | undefined };
  activateRequest: (requestId: string) => void;
  isRequestCurrent: (requestId: string) => boolean;
  isActive: () => boolean;
  isMounted: () => boolean;
  onStreamEvent: (event: AiEditStreamEvent) => void;
  showProgress: (step: AiRequestProgressStep) => void;
  startModelProcessing: () => void;
  withModelElapsedTime: (message: string) => string;
  clearStream: () => void;
  clearInstruction: () => void;
  setRequestPhase: (phase: "document") => void;
  appendMessage: (message: ChatMessage) => void;
  updateContext: (
    snapshot: AiEditorContextSnapshot,
    includeEmptyCandidates?: boolean
  ) => void;
  updateBudget: (budget: AiEditorContextBudget | undefined) => void;
  onPreviewChange: (preview: AiEditPreview) => void;
};
