import {
  Assistant,
  type AssistantProps,
  type AssistantTool,
} from "@/components/assistant";
import { reviewCaseChatHistory } from "@/services/chat-history-api";
import type { HtmlEditorElement } from "@/components/editor/HtmlEditor";
import { RobotOutlined, UploadOutlined } from "@ant-design/icons";
import { useMemo, useRef, type RefObject } from "react";
import type { EditorSelectionContext } from "../../types/editor-selection";
import type { AmendmentValidationResult } from "../../models/editor/validation";
import EditorSelectionContextCard from "./EditorSelectionContextCard";
import "./document-assistant.scss";

type DocumentAssistantProps = Readonly<{
  documentId: string;
  editorMode: AssistantProps["editorMode"];
  editorRef: RefObject<HtmlEditorElement | null>;
  onAccepted: NonNullable<AssistantProps["onAccepted"]>;
  onDismissSelectionContext: () => void;
  onPreviewChange: AssistantProps["onPreviewChange"];
  onRunValidation: (ids?: readonly string[]) => Promise<void>;
  onUploadValidationSkill: (files: FileList) => Promise<void>;
  preview: AssistantProps["preview"];
  selectionContext?: EditorSelectionContext;
  validatingIds: ReadonlySet<string>;
  validationAvailable: boolean;
  validationResults: ReadonlyMap<string, AmendmentValidationResult>;
}>;

export function DocumentAssistant({
  documentId,
  editorMode,
  editorRef,
  onAccepted,
  onDismissSelectionContext,
  onPreviewChange,
  onRunValidation,
  onUploadValidationSkill,
  preview,
  selectionContext,
  validatingIds,
  validationAvailable,
  validationResults,
}: DocumentAssistantProps) {
  const validationSkillInputRef = useRef<HTMLInputElement>(null);
  const tools = useMemo<readonly AssistantTool[]>(
    () => validationAvailable ? [
      {
        key: "validate-amendments",
        label: validatingIds.size
          ? "Validating amendments…"
          : "Validate all amendments",
        description: validationResults.size
          ? `${validationResults.size} amendment results available.`
          : "Compare the source instructions with the target document.",
        disabled: validatingIds.size > 0,
        icon: <RobotOutlined />,
        onSelect: () => onRunValidation(),
      },
      {
        key: "upload-validation-skill",
        label: "Upload Validation Skill",
        description: "Load a Skill folder containing the review rules.",
        disabled: validatingIds.size > 0,
        icon: <UploadOutlined />,
        onSelect: () => validationSkillInputRef.current?.click(),
      },
    ] : [],
    [
      onRunValidation,
      validatingIds.size,
      validationAvailable,
      validationResults.size,
    ],
  );

  return (
    <>
      <Assistant
        ariaLabel="AI document assistant"
        chatContext={
          selectionContext ? (
            <EditorSelectionContextCard
              context={selectionContext}
              onDismiss={onDismissSelectionContext}
            />
          ) : null
        }
        className="document-assistant"
        documentId={documentId}
        historyStore={reviewCaseChatHistory}
        editorMode={editorMode}
        editorRef={editorRef}
        preview={preview}
        onAccepted={onAccepted}
        onPreviewChange={onPreviewChange}
        tools={tools}
      />
      {validationAvailable ? <input
        ref={(input) => {
          validationSkillInputRef.current = input;
          input?.setAttribute("webkitdirectory", "");
          input?.setAttribute("directory", "");
        }}
        className="document-assistant__file-input"
        type="file"
        multiple
        onChange={(event) => {
          const files = event.currentTarget.files;
          if (files?.length) {
            void onUploadValidationSkill(files);
          }
          event.currentTarget.value = "";
        }}
      /> : null}
    </>
  );
}
