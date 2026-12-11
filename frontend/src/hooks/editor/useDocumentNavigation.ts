import { useCallback, useEffect, useRef, useState } from "react";
import { useBlocker, type BlockerFunction } from "react-router-dom";

/** Route changes and the editor close button share one confirmation. */
export function useDocumentNavigation({
  shouldBlock,
  flushDraft,
  onClose,
}: Readonly<{ shouldBlock: boolean; flushDraft: () => void; onClose: () => void }>) {
  const bypass = useRef(false);
  const [closeRequested, setCloseRequested] = useState(false);
  const blocker = useBlocker(useCallback<BlockerFunction>(({ currentLocation, nextLocation }) =>
    !bypass.current && shouldBlock && (
      currentLocation.pathname !== nextLocation.pathname ||
      currentLocation.search !== nextLocation.search
    ), [shouldBlock]));

  useEffect(() => {
    if (blocker.state === "blocked") flushDraft();
  }, [blocker.state, flushDraft]);

  useEffect(() => {
    if (!shouldBlock) return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      flushDraft();
      if (bypass.current) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [flushDraft, shouldBlock]);

  const requestClose = () => {
    if (shouldBlock) {
      flushDraft();
      setCloseRequested(true);
    }
    else onClose();
  };
  const cancel = () => {
    setCloseRequested(false);
    if (blocker.state === "blocked") blocker.reset();
  };
  const leave = () => {
    flushDraft();
    bypass.current = true;
    setCloseRequested(false);
    if (blocker.state === "blocked") blocker.proceed();
    else onClose();
  };

  return { open: closeRequested || blocker.state === "blocked", requestClose, cancel, leave };
}
