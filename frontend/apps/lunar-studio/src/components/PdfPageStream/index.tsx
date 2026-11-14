import { useCallback, useEffect, useRef, useState } from "react";
import { Empty } from "antd";
import Loading from "@/components/Loading";
import { renderReviewPdfPage } from "./pdfCanvas";
import type { ReviewPageImage, PageJumpTarget } from "./types";
import "./index.scss";

const ACTIVE_PAGE_SCROLL_IDLE_MS = 180;
const PDF_PAGE_VERTICAL_CROP_RATIO = 0.02;

type PdfPageStreamProps = {
  pdfUrl?: string;
  runId?: string;
  pages: ReviewPageImage[];
  activePage?: number;
  jumpTarget?: PageJumpTarget;
  onActivePageChange: (pageNumber: number) => void;
  onPageJump?: (pageNumber: number) => void;
};

function scrollElementWithinContainer(
  container: HTMLElement,
  target: HTMLElement,
  options: { behavior?: ScrollBehavior; block?: "start" | "center" } = {},
) {
  const containerBox = container.getBoundingClientRect();
  const targetBox = target.getBoundingClientRect();
  const offsetTop = targetBox.top - containerBox.top + container.scrollTop;
  const top = options.block === "center"
    ? offsetTop - Math.max(0, (container.clientHeight - targetBox.height) / 2)
    : offsetTop - 16;

  container.scrollTo({
    top: Math.max(0, top),
    behavior: options.behavior || "auto",
  });
}

function PdfPageCanvas({ pdfUrl, pageNumber }: { pdfUrl: string; pageNumber: number }) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const renderStartedRef = useRef(false);
  const [shouldRender, setShouldRender] = useState(false);
  const [renderState, setRenderState] = useState<"idle" | "loading" | "ready" | "error">("idle");
  const [aspectRatio, setAspectRatio] = useState(
    `595 / ${842 * (1 - PDF_PAGE_VERTICAL_CROP_RATIO * 2)}`,
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) {
      return undefined;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setShouldRender(true);
          observer.disconnect();
        }
      },
      { root: null, rootMargin: "900px 0px", threshold: 0.01 },
    );

    observer.observe(canvas);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !shouldRender || renderStartedRef.current) {
      return undefined;
    }

    let cancelled = false;
    renderStartedRef.current = true;
    setRenderState("loading");

    renderReviewPdfPage(pdfUrl, pageNumber, canvas)
      .then(({ width, height }) => {
        if (cancelled) {
          return;
        }
        setAspectRatio(`${width} / ${height * (1 - PDF_PAGE_VERTICAL_CROP_RATIO * 2)}`);
        setRenderState("ready");
      })
      .catch(() => {
        if (!cancelled) {
          renderStartedRef.current = false;
          setRenderState("error");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [pdfUrl, pageNumber, shouldRender]);

  return (
    <div className="pdf-page-document__canvas-frame" style={{ aspectRatio }}>
      <canvas ref={canvasRef} aria-label={`PDF page ${pageNumber}`} />
      {renderState !== "ready" ? (
        <div className="pdf-page-document__canvas-status">
          {renderState === "error" ? "Failed to render PDF page" : <Loading size="medium" />}
        </div>
      ) : null}
    </div>
  );
}

export default function PdfPageStream({
  pdfUrl,
  runId,
  pages,
  activePage,
  jumpTarget,
  onActivePageChange,
  onPageJump,
}: PdfPageStreamProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const pageRefs = useRef<Record<number, HTMLDivElement | null>>({});
  const scrollFrameRef = useRef<number | undefined>(undefined);
  const scrollIdleTimerRef = useRef<ReturnType<typeof window.setTimeout> | undefined>(undefined);
  const activePageRef = useRef(activePage);

  useEffect(() => {
    activePageRef.current = activePage;
  }, [activePage]);

  useEffect(() => () => {
    if (scrollFrameRef.current) {
      cancelAnimationFrame(scrollFrameRef.current);
    }
    if (scrollIdleTimerRef.current) {
      window.clearTimeout(scrollIdleTimerRef.current);
    }
  }, []);

  useEffect(() => {
    if (!activePage && pages.length) {
      onActivePageChange(pages[0].page_number);
    }
  }, [activePage, onActivePageChange, pages]);

  const getPageFromViewport = useCallback(() => {
    const container = containerRef.current;
    if (!container || !pages.length) {
      return undefined;
    }

    const containerBox = container.getBoundingClientRect();
    const targetY = containerBox.top + containerBox.height * 0.36;
    let nextPage = pages[0].page_number;
    let closestDistance = Number.POSITIVE_INFINITY;

    pages.forEach((page) => {
      const node = pageRefs.current[page.page_number];
      if (!node) {
        return;
      }
      const box = node.getBoundingClientRect();
      const distance = Math.abs(box.top + box.height / 2 - targetY);
      if (distance < closestDistance) {
        closestDistance = distance;
        nextPage = page.page_number;
      }
    });

    return nextPage;
  }, [pages]);

  const updateActivePageFromViewport = useCallback(() => {
    const nextPage = getPageFromViewport();
    if (nextPage && nextPage !== activePageRef.current) {
      onActivePageChange(nextPage);
    }
  }, [getPageFromViewport, onActivePageChange]);

  const scheduleActivePageUpdate = useCallback(() => {
    if (scrollIdleTimerRef.current) {
      window.clearTimeout(scrollIdleTimerRef.current);
    }
    scrollIdleTimerRef.current = window.setTimeout(() => {
      scrollIdleTimerRef.current = undefined;
      updateActivePageFromViewport();
    }, ACTIVE_PAGE_SCROLL_IDLE_MS);
  }, [updateActivePageFromViewport]);

  useEffect(() => {
    updateActivePageFromViewport();
  }, [updateActivePageFromViewport]);

  useEffect(() => {
    const container = containerRef.current;
    const target = jumpTarget ? pageRefs.current[jumpTarget.pageNumber] : undefined;
    if (!container || !target) {
      return;
    }

    scrollElementWithinContainer(container, target, {
      behavior: "smooth",
      block: "center",
    });
  }, [jumpTarget]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !pages.length) {
      return undefined;
    }

    const observer = new IntersectionObserver(
      () => {
        scheduleActivePageUpdate();
      },
      {
        root: container,
        threshold: [0, 0.25, 0.5, 0.75, 1],
      },
    );

    pages.forEach((page) => {
      const node = pageRefs.current[page.page_number];
      if (node) {
        observer.observe(node);
      }
    });

    return () => observer.disconnect();
  }, [pages, scheduleActivePageUpdate]);

  const handleScroll = () => {
    if (scrollFrameRef.current) {
      cancelAnimationFrame(scrollFrameRef.current);
    }
    scrollFrameRef.current = requestAnimationFrame(scheduleActivePageUpdate);
  };

  const handlePageActivate = (pageNumber: number) => {
    const selectedText = window.getSelection()?.toString();
    if (selectedText?.trim()) {
      return;
    }

    onPageJump?.(pageNumber);
  };

  if (!runId || !pdfUrl || !pages.length) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No PDF pages" />;
  }

  return (
    <div className="pdf-page-stream" ref={containerRef} onScroll={handleScroll}>
      {pages.map((page) => {
        const active = page.page_number === activePage;
        return (
          <div
            key={page.page_number}
            ref={(node) => {
              pageRefs.current[page.page_number] = node;
            }}
            className={`pdf-page-document ${active ? "pdf-page-document--active" : ""}`}
            role="button"
            tabIndex={0}
            onClick={() => {
              handlePageActivate(page.page_number);
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                handlePageActivate(page.page_number);
              }
            }}
          >
            <div className="pdf-page-document__label">
              <span>Page {page.page_number}</span>
              {page.has_issue ? <span>issue</span> : null}
            </div>
            <PdfPageCanvas key={`${pdfUrl}-${page.page_number}`} pdfUrl={pdfUrl} pageNumber={page.page_number} />
          </div>
        );
      })}
    </div>
  );
}
