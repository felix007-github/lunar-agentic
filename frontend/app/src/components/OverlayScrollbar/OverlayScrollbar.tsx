import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from "react";
import "./OverlayScrollbar.scss";

const PREFERRED_SCROLL_SELECTORS = [
  ".ProseMirror",
  ".cm-scroller",
  ".html-preview__document",
] as const;
const NATIVE_SCROLLBAR_HIDDEN_CLASS = "app-overlay-scrollbar-native-hidden";
const MIN_THUMB_PX = 28;
const LEAVE_HIDE_MS = 320;
const SCROLL_SHOW_MS = 900;
const RAIL_PX = 12;

type ScrollBinding = {
  element: HTMLElement;
  hadHiddenClass: boolean;
  paddingInlineEnd: string;
};

function isScrollableOverflowY(overflowY: string) {
  return overflowY === "auto" || overflowY === "scroll" || overflowY === "overlay";
}

function scrollAncestorsWithOverflowY(
  start: HTMLElement | null,
  root: HTMLElement,
) {
  const elements: HTMLElement[] = [];
  let element = start;
  while (element && root.contains(element)) {
    if (isScrollableOverflowY(getComputedStyle(element).overflowY)) {
      elements.push(element);
    }
    element = element.parentElement;
  }
  return elements;
}

function pickScrollableElement(elements: readonly HTMLElement[]) {
  return (
    elements.find((element) => element.scrollHeight > element.clientHeight + 1) ||
    elements[0] ||
    null
  );
}

function findPreferredScrollTarget(root: HTMLElement) {
  for (const selector of PREFERRED_SCROLL_SELECTORS) {
    const anchor = root.matches(selector)
      ? root
      : root.querySelector<HTMLElement>(selector);
    if (!anchor) {
      continue;
    }
    const scrollable = pickScrollableElement(
      scrollAncestorsWithOverflowY(anchor, root),
    );
    if (scrollable) {
      return scrollable;
    }
  }
  return null;
}

function resolveFromElementsAt(
  root: HTMLElement,
  x: number,
  y: number,
) {
  let elements: Element[];
  try {
    elements = document.elementsFromPoint(x, y);
  } catch {
    return null;
  }
  for (const node of elements) {
    if (!(node instanceof HTMLElement) || !root.contains(node)) {
      continue;
    }
    const scrollable = pickScrollableElement(
      scrollAncestorsWithOverflowY(node, root),
    );
    if (scrollable) {
      return scrollable;
    }
  }
  return null;
}

function resolveScrollRootByProbe(root: HTMLElement) {
  const rect = root.getBoundingClientRect();
  if (rect.width < 16 || rect.height < 16) {
    return null;
  }
  const x = Math.max(rect.left + 4, rect.right - 22);
  const y = Math.min(
    Math.max(rect.top + 24, rect.top + rect.height * 0.38),
    rect.bottom - 24,
  );
  return resolveFromElementsAt(root, x, y);
}

function resolveScrollTarget(root: HTMLElement) {
  const preferred = findPreferredScrollTarget(root);
  if (preferred) {
    return preferred;
  }
  if (isScrollableOverflowY(getComputedStyle(root).overflowY)) {
    return root;
  }
  return resolveScrollRootByProbe(root);
}

export type OverlayScrollbarProps = Readonly<{
  wrapRef: RefObject<HTMLElement | null>;
  targetSelector?: string;
  initialScrollTop?: number;
  onScrollTopChange?: (scrollTop: number) => void;
}>;

export function OverlayScrollbar({
  wrapRef,
  targetSelector,
  initialScrollTop,
  onScrollTopChange,
}: OverlayScrollbarProps) {
  const railRef = useRef<HTMLDivElement>(null);
  const thumbRef = useRef<HTMLDivElement>(null);
  const bindingRef = useRef<ScrollBinding | null>(null);
  const leaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const scrollShowTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const dragRef = useRef<{ originY: number; originScroll: number } | null>(null);
  const scrollActionRef = useRef<() => void>(() => undefined);
  const syncRef = useRef<() => void>(() => undefined);
  const layoutRetryRef = useRef(0);
  const layoutRafRef = useRef(0);
  const wheelProbeRef = useRef<{ x: number; y: number } | null>(null);
  const metricsRafRef = useRef(0);

  const [thumb, setThumb] = useState({ height: 0, top: 0, hidden: true });
  const [railOpacity, setRailOpacity] = useState(0);
  const [railLayout, setRailLayout] = useState({ top: 0, right: 0, height: 0 });

  const clearLeaveTimer = useCallback(() => {
    if (leaveTimerRef.current) {
      clearTimeout(leaveTimerRef.current);
      leaveTimerRef.current = null;
    }
  }, []);

  const updateMetrics = useCallback(function updateMetrics() {
    const scrollElement = bindingRef.current?.element;
    const rail = railRef.current;
    const wrap = wrapRef.current;
    if (!scrollElement || !rail || !wrap) {
      layoutRetryRef.current = 0;
      return;
    }

    const wrapRect = wrap.getBoundingClientRect();
    const elementRect = scrollElement.getBoundingClientRect();
    const top = Math.max(0, elementRect.top - wrapRect.top);
    const right = Math.max(0, wrapRect.right - elementRect.right);
    const height = Math.max(0, elementRect.height);
    setRailLayout((previous) =>
      Math.abs(previous.top - top) < 0.5 &&
      Math.abs(previous.right - right) < 0.5 &&
      Math.abs(previous.height - height) < 0.5
        ? previous
        : { top, right, height },
    );

    const { scrollHeight, clientHeight, scrollTop } = scrollElement;
    if (scrollHeight <= clientHeight + 1) {
      if (layoutRetryRef.current < 64) {
        layoutRetryRef.current += 1;
        cancelAnimationFrame(layoutRafRef.current);
        layoutRafRef.current = requestAnimationFrame(updateMetrics);
        return;
      }
      layoutRetryRef.current = 0;
      setThumb({ height: 0, top: 0, hidden: true });
      return;
    }

    layoutRetryRef.current = 0;
    const track = height || rail.clientHeight;
    const thumbHeight = Math.max(
      MIN_THUMB_PX,
      Math.round((clientHeight / scrollHeight) * track),
    );
    const maxScroll = scrollHeight - clientHeight;
    const travel = Math.max(1, track - thumbHeight);
    const ratio = maxScroll > 0 ? scrollTop / maxScroll : 0;
    setThumb({
      height: thumbHeight,
      top: Math.round(ratio * travel),
      hidden: false,
    });
  }, [wrapRef]);

  const scheduleMetrics = useCallback(() => {
    cancelAnimationFrame(metricsRafRef.current);
    metricsRafRef.current = requestAnimationFrame(updateMetrics);
  }, [updateMetrics]);

  const showRail = useCallback(() => {
    clearLeaveTimer();
    setRailOpacity(1);
  }, [clearLeaveTimer]);

  const scheduleHideRail = useCallback(() => {
    clearLeaveTimer();
    leaveTimerRef.current = setTimeout(() => {
      leaveTimerRef.current = null;
      if (!wrapRef.current?.matches(":hover")) {
        setRailOpacity(0);
      }
    }, LEAVE_HIDE_MS);
  }, [clearLeaveTimer, wrapRef]);

  const flashFromScroll = useCallback(() => {
    showRail();
    if (scrollShowTimerRef.current) {
      clearTimeout(scrollShowTimerRef.current);
    }
    scrollShowTimerRef.current = setTimeout(() => {
      scrollShowTimerRef.current = null;
      if (!wrapRef.current?.matches(":hover")) {
        scheduleHideRail();
      }
    }, SCROLL_SHOW_MS);
  }, [scheduleHideRail, showRail, wrapRef]);

  const handleScroll = useCallback(() => {
    const scrollElement = bindingRef.current?.element;
    if (scrollElement) {
      onScrollTopChange?.(scrollElement.scrollTop);
    }
    scrollActionRef.current();
  }, [onScrollTopChange]);

  useEffect(() => {
    scrollActionRef.current = () => {
      scheduleMetrics();
      flashFromScroll();
    };
  }, [flashFromScroll, scheduleMetrics]);

  const bindScrollElement = useCallback(
    (next: HTMLElement | null) => {
      const current = bindingRef.current;
      if (next === current?.element) {
        scheduleMetrics();
        return;
      }
      layoutRetryRef.current = 0;
      if (current) {
        if (!current.hadHiddenClass) {
          current.element.classList.remove(NATIVE_SCROLLBAR_HIDDEN_CLASS);
        }
        current.element.style.paddingInlineEnd = current.paddingInlineEnd;
        current.element.removeEventListener("scroll", handleScroll);
      }
      bindingRef.current = next
        ? {
            element: next,
            hadHiddenClass: next.classList.contains(NATIVE_SCROLLBAR_HIDDEN_CLASS),
            paddingInlineEnd: next.style.paddingInlineEnd,
          }
        : null;
      if (!next) {
        setThumb({ height: 0, top: 0, hidden: true });
        return;
      }
      next.classList.add(NATIVE_SCROLLBAR_HIDDEN_CLASS);
      next.style.paddingInlineEnd = `${RAIL_PX}px`;
      next.addEventListener("scroll", handleScroll, { passive: true });
      if (initialScrollTop !== undefined) {
        const maxScrollTop = Math.max(0, next.scrollHeight - next.clientHeight);
        next.scrollTop = Math.min(Math.max(0, initialScrollTop), maxScrollTop);
      }
      scheduleMetrics();
    },
    [handleScroll, initialScrollTop, scheduleMetrics],
  );

  const resolveTarget = useCallback(() => {
    const root = wrapRef.current;
    if (!root) {
      return null;
    }
    if (targetSelector) {
      wheelProbeRef.current = null;
      try {
        const scope = root.querySelector<HTMLElement>(targetSelector);
        return scope ? resolveScrollTarget(scope) : null;
      } catch {
        return null;
      }
    }

    const wheelProbe = wheelProbeRef.current;
    wheelProbeRef.current = null;
    if (wheelProbe) {
      const hit = resolveFromElementsAt(root, wheelProbe.x, wheelProbe.y);
      if (hit) {
        return hit;
      }
    }
    const current = bindingRef.current?.element;
    if (current && root.contains(current)) {
      return current;
    }
    return resolveScrollTarget(root);
  }, [targetSelector, wrapRef]);

  useEffect(() => {
    const root = wrapRef.current;
    if (!root) {
      return;
    }
    let observedScroll: Element | null = null;
    const resizeObserver = new ResizeObserver(() => {
      syncRef.current();
      scheduleMetrics();
    });
    const sync = () => {
      const scrollElement = resolveTarget();
      if (observedScroll && observedScroll !== scrollElement) {
        resizeObserver.unobserve(observedScroll);
      }
      observedScroll = scrollElement;
      bindScrollElement(scrollElement);
      if (scrollElement) {
        resizeObserver.observe(scrollElement);
      }
    };

    resizeObserver.observe(root);
    queueMicrotask(() => {
      if (railRef.current) {
        resizeObserver.observe(railRef.current);
      }
      sync();
    });
    syncRef.current = sync;
    sync();
    const resyncDelays = [0, 32, 120, 320, 600, 1400].map((milliseconds) =>
      globalThis.setTimeout(sync, milliseconds),
    );
    let mutationRaf = 0;
    const mutationObserver = new MutationObserver((mutations) => {
      const activePaneChanged = mutations.some(
        (mutation) =>
          mutation.type === "childList" ||
          (mutation.target instanceof HTMLElement &&
            mutation.target.classList.contains("html-editor__pane")),
      );
      const current = bindingRef.current?.element;
      if (
        (!activePaneChanged && current && root.contains(current)) ||
        mutationRaf
      ) {
        return;
      }
      mutationRaf = requestAnimationFrame(() => {
        mutationRaf = 0;
        sync();
      });
    });
    mutationObserver.observe(root, {
      attributes: true,
      attributeFilter: ["class"],
      childList: true,
      subtree: true,
    });
    const handleWindowResize = () => {
      sync();
      scheduleMetrics();
    };
    globalThis.addEventListener("resize", handleWindowResize);
    const visualViewport = globalThis.visualViewport;
    visualViewport?.addEventListener("resize", handleWindowResize);
    visualViewport?.addEventListener("scroll", handleWindowResize);

    return () => {
      for (const id of resyncDelays) {
        clearTimeout(id);
      }
      cancelAnimationFrame(mutationRaf);
      mutationObserver.disconnect();
      resizeObserver.disconnect();
      globalThis.removeEventListener("resize", handleWindowResize);
      visualViewport?.removeEventListener("resize", handleWindowResize);
      visualViewport?.removeEventListener("scroll", handleWindowResize);
      syncRef.current = () => undefined;
      bindScrollElement(null);
      cancelAnimationFrame(metricsRafRef.current);
      cancelAnimationFrame(layoutRafRef.current);
    };
  }, [bindScrollElement, resolveTarget, scheduleMetrics, wrapRef]);

  useEffect(
    () => () => {
      clearLeaveTimer();
      if (scrollShowTimerRef.current) {
        clearTimeout(scrollShowTimerRef.current);
      }
    },
    [clearLeaveTimer],
  );

  useEffect(() => {
    const wrap = wrapRef.current;
    if (!wrap) {
      return;
    }
    const handlePointerEnter = () => {
      syncRef.current();
      showRail();
    };
    const handlePointerLeave = () => scheduleHideRail();
    wrap.addEventListener("pointerenter", handlePointerEnter);
    wrap.addEventListener("pointerleave", handlePointerLeave);
    return () => {
      wrap.removeEventListener("pointerenter", handlePointerEnter);
      wrap.removeEventListener("pointerleave", handlePointerLeave);
    };
  }, [scheduleHideRail, showRail, wrapRef]);

  useEffect(() => {
    const wrap = wrapRef.current;
    if (!wrap) {
      return;
    }
    const handleWheel = (event: WheelEvent) => {
      wheelProbeRef.current = { x: event.clientX, y: event.clientY };
      syncRef.current();
      scheduleMetrics();
    };
    wrap.addEventListener("wheel", handleWheel, { passive: true, capture: true });
    return () =>
      wrap.removeEventListener("wheel", handleWheel, { capture: true });
  }, [scheduleMetrics, wrapRef]);

  useEffect(() => {
    const handleLoad = () => syncRef.current();
    if (document.readyState === "complete") {
      handleLoad();
    } else {
      globalThis.addEventListener("load", handleLoad);
    }
    return () => globalThis.removeEventListener("load", handleLoad);
  }, []);

  const handleThumbPointerDown = (
    event: ReactPointerEvent<HTMLDivElement>,
  ) => {
    const scrollElement = bindingRef.current?.element;
    if (!scrollElement || thumb.hidden) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    dragRef.current = {
      originY: event.clientY,
      originScroll: scrollElement.scrollTop,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const handleThumbPointerMove = (
    event: ReactPointerEvent<HTMLDivElement>,
  ) => {
    const drag = dragRef.current;
    const scrollElement = bindingRef.current?.element;
    const rail = railRef.current;
    if (!drag || !scrollElement || !rail || thumb.hidden) {
      return;
    }
    const track = railLayout.height || rail.clientHeight;
    const thumbHeight = thumbRef.current?.offsetHeight ?? MIN_THUMB_PX;
    const travel = Math.max(1, track - thumbHeight);
    const maxScroll = Math.max(
      1,
      scrollElement.scrollHeight - scrollElement.clientHeight,
    );
    const deltaY = event.clientY - drag.originY;
    scrollElement.scrollTo({
      top: Math.max(
        0,
        Math.min(maxScroll, drag.originScroll + (deltaY / travel) * maxScroll),
      ),
    });
    scheduleMetrics();
  };

  const handleThumbPointerUp = (event: ReactPointerEvent<HTMLDivElement>) => {
    dragRef.current = null;
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // Pointer capture may already be released outside the document.
    }
  };

  return (
    <div className="app-overlay-scrollbar" aria-hidden="true">
      <div
        ref={railRef}
        className="app-overlay-scrollbar__rail"
        style={{
          width: RAIL_PX,
          top: railLayout.height > 0 ? railLayout.top : 0,
          right: railLayout.right,
          height: railLayout.height > 0 ? railLayout.height : undefined,
          bottom: railLayout.height > 0 ? "auto" : 0,
          opacity: thumb.hidden ? 0 : railOpacity,
          transition: "opacity 0.22s ease",
        }}
      >
        {thumb.hidden ? null : (
          <div
            ref={thumbRef}
            className="app-overlay-scrollbar__thumb"
            style={{ height: thumb.height, top: thumb.top }}
            onPointerDown={handleThumbPointerDown}
            onPointerMove={handleThumbPointerMove}
            onPointerUp={handleThumbPointerUp}
            onPointerCancel={handleThumbPointerUp}
          />
        )}
      </div>
    </div>
  );
}
