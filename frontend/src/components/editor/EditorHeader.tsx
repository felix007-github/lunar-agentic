import { WtButton, WtIcon, WtTooltip } from "@mache-hangar/components/react";
import { CloseOutlined } from "@ant-design/icons";
import { Modal } from "antd";
import { useState } from "react";
import "./styles.scss";

type EditorHeaderProps = Readonly<{
  canSave: boolean;
  onClose: () => void;
  onSave: () => void;
  pdfUrl?: string;
  saving: boolean;
  title: string;
}>;

export function EditorHeader({
  canSave,
  onClose,
  onSave,
  pdfUrl,
  saving,
  title,
}: EditorHeaderProps) {
  const [closeConfirmationOpen, setCloseConfirmationOpen] = useState(false);

  return (
    <>
      <header className="document-page__content-title">
        <button
          type="button"
          className="document-page__header-close"
          aria-label="Close document"
          title="Close document"
          onClick={() => setCloseConfirmationOpen(true)}
        >
          <CloseOutlined aria-hidden="true" />
        </button>
        <strong>{title}</strong>
        <div className="document-page__header-controls">
          <div className="document-page__header-actions">
            <WtTooltip content="Open source PDF in a new tab">
              <WtButton
                disabled={!pdfUrl}
                aria-label="Open source PDF in a new tab"
                onClick={() => {
                  if (pdfUrl) window.open(pdfUrl, "_blank", "noopener,noreferrer");
                }}
                plain
                size="medium"
                style={{ width: "32px", height: "32px", padding: 0, justifyContent: "center" }}
              >
                <WtIcon slot="before" name="file_document_filled" size="20px" aria-hidden="true" />
              </WtButton>
            </WtTooltip>
            <WtButton
              disabled={!canSave || saving}
              loading={saving}
              onClick={onSave}
              plain
              size="medium"
              style={{ height: "32px" }}
              title={canSave ? "Save HTML" : "Save is unavailable"}
            >
              Save
            </WtButton>
          </div>
        </div>
      </header>
      <Modal
        centered
        destroyOnHidden
        open={closeConfirmationOpen}
        title="Close document?"
        okText="Close"
        cancelText="Cancel"
        okType="danger"
        maskClosable={false}
        onCancel={() => setCloseConfirmationOpen(false)}
        onOk={() => {
          setCloseConfirmationOpen(false);
          onClose();
        }}
      >
        Are you sure you want to close this page? Unsaved changes will be lost.
      </Modal>
    </>
  );
}
