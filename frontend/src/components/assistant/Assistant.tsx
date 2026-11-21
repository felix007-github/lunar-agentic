import { AssistantPanel } from "./panels/AssistantPanel";
import { AssistantComposer } from "./AssistantComposer";
import { AssistantMessages } from "./AssistantMessages";
import { useAssistantSession } from "../../hooks/assistant/useAssistantSession";
import type { AssistantProps } from "../../models/assistant/types";
import "./styles.scss";
export type { AssistantProps, AssistantTool } from "../../models/assistant/types";

export function Assistant(props: AssistantProps) {
  return <DocumentAssistant key={props.documentId} {...props} />;
}

function DocumentAssistant(props: AssistantProps) {
  const {
    ariaLabel = "AI edit assistant",
    className,
    panelWidth,
    style,
    defaultView,
    secondaryPanel,
    title,
    editorRef,
    editorMode,
    preview,
    chatContext,
    tools,
  } = props;
  const session = useAssistantSession(props);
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
          <AssistantMessages
            session={session}
            editorRef={editorRef}
            editorMode={editorMode}
            preview={preview}
          />
          <AssistantComposer
            session={session}
            preview={preview}
            chatContext={chatContext}
            tools={tools}
          />
        </>
      }
    />
  );
}
