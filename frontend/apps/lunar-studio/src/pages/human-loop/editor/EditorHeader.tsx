import { WtButton } from "@mache-hangar/components/react";
import { Modal } from "antd";
import { useState } from "react";
import "./styles.scss";

type EditorHeaderProps = Readonly<{
  canSave: boolean;
  onClose: () => void;
  onSave: () => void;
  saving: boolean;
  title: string;
}>;

export function EditorHeader({
  canSave,
  onClose,
  onSave,
  saving,
  title,
}: EditorHeaderProps) {
  const [closeConfirmationOpen, setCloseConfirmationOpen] = useState(false);

  return (
    <>
      <header className="document-page__content-title">
        <strong>{title}</strong>
        <div className="document-page__header-controls">
          <div className="document-page__header-actions">
            <WtButton
              plain
              size="medium"
              className="document-page__header-action--reset"
              onClick={() => setCloseConfirmationOpen(true)}
            >
              Close
            </WtButton>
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
