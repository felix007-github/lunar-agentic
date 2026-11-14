import { WtButton, WtIcon } from "@mache-hangar/components/react";
import { OriginalPdfPreview } from "./OriginalPdfPreview";

type PdfHtmlHeaderProps = {
  pdfDownload: () => void | Promise<void>;
  activePage?: number;
  fileLabel?: string;
  pdfUrl?: string;
  saving: boolean;
  disabled: boolean;
  onDownload: () => void | Promise<void>;
  onSave: () => void | Promise<void>;
};

export function PdfHtmlHeader({
  activePage,
  fileLabel,
  pdfUrl,
  saving,
  disabled,
  onDownload,
  onSave,
  pdfDownload,
}: PdfHtmlHeaderProps) {

  return (
    <div className="pdf-html-header">
      <div className="pdf-html-header-copy">
        <div className="h5">
          <span>File：</span>
          {fileLabel ? (
            <OriginalPdfPreview
              activePage={activePage}
              className="pdf-html-file-link"
              pdfUrl={pdfUrl}
              triggerLabel={fileLabel}
            />
          ) : null}
          {pdfUrl && <div className="download-btn">
            <WtIcon name="download" size="24" onClick={() => void pdfDownload()}/>
          </div>}
        </div>
        <p className="pdf-html-header-description">
          Scroll PDF pages and inspect the corresponding review HTML.
        </p>
      </div>
      <div className="pdf-html-run-control">
        <WtButton
          plain
          type="primary"
          size="small"
          onClick={() => void onDownload()}
          disabled={disabled || saving}
        >
          Download
        </WtButton>
        <WtButton
          type="primary"
          size="small"
          loading={saving}
          onClick={() => void onSave()}
          disabled={disabled || saving}
        >
          Save
        </WtButton>
      </div>
    </div>
  );
}
