import { WtIcon } from "@mache-hangar/components/react";
import { CloseOutlined } from "@ant-design/icons";
import { Tooltip } from "antd";
import type { ReactNode } from "react";
import { UiButton } from "../common/UiButton";
import "./styles.scss";

type EditorHeaderProps = Readonly<{
  canSave: boolean;
  onClose: () => void;
  onSave: () => void;
  pdfUrl?: string;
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
  pdfUrl,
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
            {(!actions || pdfUrl) && (
              <Tooltip
                title="Open source PDF in a new tab"
                placement="left"
                trigger={["hover", "focus"]}
                getPopupContainer={trigger => trigger.ownerDocument.body}
              >
                <span className="document-page__pdf-action">
                  <UiButton
                    disabled={!pdfUrl}
                    aria-label="Open source PDF in a new tab"
                    onPress={() => {
                      if (pdfUrl) window.open(pdfUrl, "_blank", "noopener,noreferrer");
                    }}
                    plain
                    size="medium"
                    style={{ width: "32px", height: "32px", padding: 0, justifyContent: "center" }}
                  >
                    <WtIcon slot="before" name="file_document_filled" size="20px" aria-hidden="true" />
                  </UiButton>
                </span>
              </Tooltip>
            )}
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
