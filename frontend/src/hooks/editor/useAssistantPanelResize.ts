import { PanelResizer } from "@/components/common/panel-resizer";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from "react";

const storageKey = "lunar-agent-document-assistant-width-v1";
export const assistantPanelMinWidth = 300;
export const assistantPanelMaxWidth = 700;
const defaultWidth = 400;
const resizerWidth = 9;

function clampWidth(value: number, availableMax = assistantPanelMaxWidth) {
  const upperBound = Math.max(
    assistantPanelMinWidth,
    Math.min(assistantPanelMaxWidth, availableMax),
  );
  return Math.min(upperBound, Math.max(assistantPanelMinWidth, value));
}

function getInitialWidth() {
  const stored = Number(window.localStorage.getItem(storageKey));
  return Number.isFinite(stored) && stored > 0
    ? clampWidth(stored)
    : defaultWidth;
}

type UseAssistantPanelResizeOptions = Readonly<{
  editorColumnRef: RefObject<HTMLElement | null>;
  layoutRef: RefObject<HTMLElement | null>;
}>;

export function useAssistantPanelResize({
  editorColumnRef,
  layoutRef,
}: UseAssistantPanelResizeOptions) {
  const resizeSessionRef = useRef<
    | {
        pointerId: number;
        startWidth: number;
        startX: number;
      }
    | undefined
  >(undefined);
  const [width, setWidth] = useState(getInitialWidth);
  const [isResizing, setIsResizing] = useState(false);

  const getAvailableWidth = useCallback(() => {
    const layoutWidth = layoutRef.current?.getBoundingClientRect().width;
    const editorMinWidth = editorColumnRef.current
      ? Number.parseFloat(
          window.getComputedStyle(editorColumnRef.current).minWidth,
        )
      : 360;
    if (!layoutWidth || !Number.isFinite(editorMinWidth)) {
      return assistantPanelMaxWidth;
    }
    return layoutWidth - editorMinWidth - resizerWidth;
  }, [editorColumnRef, layoutRef]);

  useEffect(() => {
    const clampToLayout = () => {
      setWidth((currentWidth) =>
        clampWidth(currentWidth, getAvailableWidth()),
      );
    };
    const frame = window.requestAnimationFrame(clampToLayout);
    const observer = typeof ResizeObserver === "undefined"
      ? undefined
      : new ResizeObserver(clampToLayout);
    if (layoutRef.current) {
      observer?.observe(layoutRef.current);
    }
    window.addEventListener("resize", clampToLayout);
    return () => {
      window.cancelAnimationFrame(frame);
      observer?.disconnect();
      window.removeEventListener("resize", clampToLayout);
    };
  }, [getAvailableWidth, layoutRef]);

  useEffect(() => {
    window.localStorage.setItem(storageKey, String(width));
  }, [width]);

  const finishResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (resizeSessionRef.current?.pointerId !== event.pointerId) {
      return;
    }
    resizeSessionRef.current = undefined;
    setIsResizing(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
  };

  const resizerProps: ComponentProps<typeof PanelResizer> = {
    active: isResizing,
    className: "document-page__chat-resizer",
    label: "Resize AI assistant",
    min: assistantPanelMinWidth,
    max: assistantPanelMaxWidth,
    value: Math.round(width),
    tabIndex: 0,
    onDoubleClick: () =>
      setWidth(clampWidth(defaultWidth, getAvailableWidth())),
    onKeyDown: (event) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
        return;
      }
      event.preventDefault();
      const delta = event.shiftKey ? 40 : 16;
      setWidth((currentWidth) =>
        clampWidth(
          currentWidth + (event.key === "ArrowLeft" ? delta : -delta),
          getAvailableWidth(),
        ),
      );
    },
    onPointerDown: (event) => {
      if (event.button !== 0) {
        return;
      }
      event.preventDefault();
      event.currentTarget.setPointerCapture(event.pointerId);
      resizeSessionRef.current = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startWidth: width,
      };
      setIsResizing(true);
    },
    onPointerMove: (event) => {
      const session = resizeSessionRef.current;
      if (!session || session.pointerId !== event.pointerId) {
        return;
      }
      setWidth(
        clampWidth(
          session.startWidth + (session.startX - event.clientX),
          getAvailableWidth(),
        ),
      );
    },
    onPointerUp: finishResize,
    onPointerCancel: finishResize,
    onLostPointerCapture: () => {
      resizeSessionRef.current = undefined;
      setIsResizing(false);
    },
  };

  return {
    isResizing,
    layoutStyle: {
      "--document-chat-width": `${width}px`,
    } as CSSProperties,
    resizerProps,
  } as const;
}
