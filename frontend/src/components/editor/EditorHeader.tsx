import { CloseOutlined } from "@ant-design/icons";
import type { ReactNode } from "react";
import { UiButton } from "../common/UiButton";
import "./styles.scss";

type EditorHeaderProps = Readonly<{
  canSave: boolean;
  onClose: () => void;
  onSave: () => void;
  saving: boolean;
  title: string;
  actions?: ReactNode;
  editPresence?: ReactNode;
  saveStatus?: ReactNode;
}>;

export function EditorHeader({
  canSave,
  onClose,
  onSave,
  saving,
  title,
  actions,
  editPresence,
  saveStatus,
}: EditorHeaderProps) {

  return (
    <>
      <header className="workspace-header document-page__content-title">
        <button
          type="button"
          className="document-page__header-close"
          aria-label="Close document"
          title="Close document"
          onClick={onClose}
        >
          <CloseOutlined aria-hidden="true" />
        </button>
        <strong>{title}</strong>
        <div className="document-page__header-controls">
          {editPresence}
          {saveStatus}
          <div className="document-page__header-actions">
            {actions ?? (
              <UiButton
                disabled={!canSave || saving}
                loading={saving}
                onPress={onSave}
                plain
                size="medium"
                style={{ height: "32px" }}
                title={canSave ? "Save HTML" : "Save is unavailable"}
              >
                Save
              </UiButton>
            )}
          </div>
        </div>
      </header>
    </>
  );
}
