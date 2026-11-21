import { WtIcon } from "@mache-hangar/components/react";
import { CloseOutlined } from "@ant-design/icons";
import type { EditorSelectionContext } from "../../types/editor-selection";

type EditorSelectionContextCardProps = Readonly<{
  context: EditorSelectionContext;
  onDismiss: () => void;
}>;

export default function EditorSelectionContextCard({
  context,
  onDismiss,
}: EditorSelectionContextCardProps) {
  return (
    <section
      className="document-selection-context"
      aria-label="Selected document text"
    >
      {context.label ? (
        <span className="document-selection-context__node-label">
          # {context.label}
        </span>
      ) : (
        <span className="document-selection-context__marker" aria-hidden="true">
          <WtIcon name="arrow_downright" size="18" />
        </span>
      )}
      <span
        className="document-selection-context__text"
        title={context.text}
      >
        {context.text}
      </span>
      <button
        type="button"
        className="document-selection-context__dismiss"
        aria-label="Remove selection context"
        title="Remove selection context"
        onClick={onDismiss}
      >
        <CloseOutlined aria-hidden="true" />
      </button>
    </section>
  );
}
