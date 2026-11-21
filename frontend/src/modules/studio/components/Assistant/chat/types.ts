import type { CSSProperties, ReactNode, RefObject } from "react";
import type { HtmlEditorElement } from "@studio/components/HtmlEditor";
import type {
  AiEditPreviewSnapshot,
  HtmlEditorMode,
} from "../../../editor/index";
import type {
  AssistantPanelView,
  AssistantSecondaryPanel,
} from "../panel/AssistantPanel";
import type { AiEditTransport, AiRetrievalTransport } from "../ai/index";
import type { ChatHistoryStore } from "./chat-history";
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
  historyStore?: ChatHistoryStore;
};

export type AssistantTool = Readonly<{
  description?: ReactNode;
  disabled?: boolean;
  icon?: ReactNode;
  key: string;
  label: ReactNode;
  onSelect: () => Promise<void> | void;
}>;
