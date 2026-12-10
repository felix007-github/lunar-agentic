import { WtIcon } from "@mache-hangar/components/react";
import { CloseOutlined } from "@ant-design/icons";
import { Modal, Tooltip } from "antd";
import { useState, type ReactNode } from "react";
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
}>;

export function EditorHeader({
  canSave,
  onClose,
  onSave,
  pdfUrl,
  saving,
  title,
  actions,
}: EditorHeaderProps) {
  const [closeConfirmationOpen, setCloseConfirmationOpen] = useState(false);

  return (
    <>
      <header className="workspace-header document-page__content-title">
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
      <Modal
        className="document-close-modal"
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
