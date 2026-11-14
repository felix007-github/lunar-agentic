import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { WtIcon } from "@mache-hangar/components/react"
import "../styles/OriginalPdfPreview.scss";
type OriginalPdfPreviewProps = {
  activePage?: number;
  className?: string;
  pdfUrl?: string;
  triggerLabel?: string;
};

export function OriginalPdfPreview({
  activePage,
  className,
  pdfUrl,
  triggerLabel = "Original PDF",
}: OriginalPdfPreviewProps) {
  const [open, setOpen] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [position, setPosition] = useState({ x: 0, y: 0 });
  const dragStartRef = useRef({
    originX: 0,
    originY: 0,
    startX: 0,
    startY: 0,
  });
  const previewUrl = useMemo(() => {
    if (!pdfUrl || !activePage) {
      return undefined;
    }

    return `${pdfUrl}#page=${activePage}&toolbar=0&navpanes=0`;
  }, [activePage, pdfUrl]);

  const handleDragStart = useCallback(
    (event: React.MouseEvent<HTMLDivElement>) => {
      if (event.button !== 0) {
        return;
      }

      dragStartRef.current = {
        originX: position.x,
        originY: position.y,
        startX: event.clientX,
        startY: event.clientY,
      };
      setDragging(true);
      event.preventDefault();
    },
    [position.x, position.y],
  );

  useEffect(() => {
    if (!dragging) {
      return undefined;
    }

    const handleMouseMove = (event: MouseEvent) => {
      const { originX, originY, startX, startY } = dragStartRef.current;
      setPosition({
        x: originX + event.clientX - startX,
        y: originY + event.clientY - startY,
      });
    };
    const handleMouseUp = () => {
      setDragging(false);
    };

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);

    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [dragging]);

  return (
    <>
      <button
        type="button"
        className={className}
        disabled={!previewUrl}
        onClick={() => setOpen(true)}
      >
        {triggerLabel}
      </button>
      {open ? (
        <div
          className={`pdf-html-native-pdf-popover ${
            dragging ? "pdf-html-native-pdf-popover--dragging" : ""
          }`}
          style={{
            transform: `translate(${position.x}px, ${position.y}px)`,
          }}
        >
          <div
            className="pdf-html-native-pdf-drag-handle"
            onMouseDown={handleDragStart}
          >
            <span>{`${triggerLabel}${activePage ? ` - Page ${activePage}` : ""}`}</span>
            <WtIcon name="clear" className="pdf-html-native-pdf-close" size="26px" onClick={() => setOpen(false)} />
          </div>
          <div className="pdf-html-native-pdf-popover-body">
            {previewUrl ? (
              <iframe
                className="pdf-html-native-pdf-frame"
                src={previewUrl}
                title="Original PDF"
              />
            ) : null}
          </div>
        </div>
      ) : null}
    </>
  );
}
