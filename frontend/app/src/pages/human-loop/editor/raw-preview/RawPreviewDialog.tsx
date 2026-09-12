import { WtNotificationService } from "@lpcp/components/react";
import { WtCodeEditor, WtHtmlPreview } from "@lpcp/html-editor/react";
import type { RichEditorNodeClickDetail } from "@lpcp/html-editor/core";
import { Button, Modal, Tabs } from "antd";
import {
  useCallback,
  useRef,
  useState,
  type ComponentRef,
} from "react";
import "./styles.scss";

type RawPreviewTab = "raw" | "preview";

type RawPreviewDialogProps = Readonly<{
  content: string;
  revealTarget?: RichEditorNodeClickDetail;
  onApply: (html: string) => Promise<void> | void;
  onClose: () => void;
}>;

export function RawPreviewDialog({
  content,
  revealTarget,
  onApply,
  onClose,
}: RawPreviewDialogProps) {
  const codeEditorRef = useRef<ComponentRef<typeof WtCodeEditor>>(null);
  const [activeTab, setActiveTab] = useState<RawPreviewTab>("raw");
  const [snapshotHtml, setSnapshotHtml] = useState(content);
  const [applying, setApplying] = useState(false);
  const [formatting, setFormatting] = useState(false);

  const readRawHtml = useCallback(async () => {
    return (await codeEditorRef.current?.getValue(false)) ?? snapshotHtml;
  }, [snapshotHtml]);

  const handleTabChange = useCallback(
    async (key: string) => {
      if (key !== "raw" && key !== "preview") {
        return;
      }
      if (key === "preview") {
        setSnapshotHtml(await readRawHtml());
      }
      setActiveTab(key);
      if (key === "raw") {
        window.requestAnimationFrame(() => {
          void codeEditorRef.current?.layout();
        });
      }
    },
    [readRawHtml],
  );

  const handleApply = useCallback(async () => {
    if (applying) {
      return;
    }
    setApplying(true);
    try {
      const html = activeTab === "raw" ? await readRawHtml() : snapshotHtml;
      await onApply(html);
    } catch (error) {
      WtNotificationService.error(
        error instanceof Error
          ? error.message
          : "Failed to apply the raw HTML.",
      );
    } finally {
      setApplying(false);
    }
  }, [activeTab, applying, onApply, readRawHtml, snapshotHtml]);

  const handleFormat = useCallback(async () => {
    if (formatting) {
      return;
    }
    setFormatting(true);
    try {
      await codeEditorRef.current?.formatDocument();
    } finally {
      setFormatting(false);
    }
  }, [formatting]);

  const prepareRawEditor = useCallback(async () => {
    const editor = codeEditorRef.current;
    if (!editor) {
      return;
    }
    await editor.formatDocument();
    await editor.layout();
    if (revealTarget) {
      await editor.revealTarget(revealTarget);
    }
  }, [revealTarget]);

  return (
    <Modal
      open
      destroyOnHidden
      centered
      width="calc(100vw - 200px)"
      rootClassName="document-raw-preview-modal"
      title="Document HTML"
      okText="Apply"
      cancelText="Cancel"
      confirmLoading={applying}
      maskClosable={false}
      onCancel={onClose}
      onOk={() => void handleApply()}
      afterOpenChange={(open) => {
        if (open) {
          void prepareRawEditor();
        }
      }}
    >
      <Tabs
        activeKey={activeTab}
        className="document-raw-preview"
        items={[
          {
            key: "raw",
            label: "Raw Editor",
            children: (
              <div className="document-raw-preview__pane">
                <div className="document-raw-preview__toolbar">
                  <Button
                    size="small"
                    loading={formatting}
                    onClick={() => void handleFormat()}
                  >
                    Format
                  </Button>
                </div>
                <WtCodeEditor
                  ref={codeEditorRef}
                  content={snapshotHtml}
                  format
                  language="html"
                />
              </div>
            ),
          },
          {
            key: "preview",
            label: "Preview",
            children: (
              <div className="document-raw-preview__pane document-raw-preview__pane--preview">
                <WtHtmlPreview content={snapshotHtml} showChangedText />
              </div>
            ),
          },
        ]}
        onChange={(key) => void handleTabChange(key)}
      />
    </Modal>
  );
}
