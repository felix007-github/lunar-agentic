import { useEffect, type RefObject } from "react";
import type { HtmlEditorMode } from "../editor";

const caretNavigationKeys = new Set([
  "ArrowUp",
  "ArrowDown",
  "ArrowLeft",
  "ArrowRight",
  "Home",
  "End",
  "PageUp",
  "PageDown",
  "Backspace",
  "Delete",
  "Enter",
  "Tab",
]);

function getCaretRect(editable: HTMLElement, mode: HtmlEditorMode) {
  const selection = editable.ownerDocument.getSelection();
  if (selection?.focusNode && editable.contains(selection.focusNode)) {
    const range = editable.ownerDocument.createRange();
    range.setStart(selection.focusNode, selection.focusOffset);
    range.collapse(true);
    const rect = range.getBoundingClientRect();
    if (rect.height > 0) return rect;

    if (mode === "raw") {
      const focusElement = selection.focusNode instanceof Element
        ? selection.focusNode
        : selection.focusNode.parentElement;
      const line = focusElement?.closest<HTMLElement>(".cm-line");
      if (line && editable.contains(line) && line.textContent === "") {
        const lineRect = line.getBoundingClientRect();
        if (lineRect.height > 0) return lineRect;
      }
    }
  }

  if (mode === "raw") {
    const cursor = editable
      .closest(".cm-editor")
      ?.querySelector<HTMLElement>(".cm-cursor-primary, .cm-cursor");
    if (cursor && getComputedStyle(cursor).visibility !== "hidden") {
      const rect = cursor.getBoundingClientRect();
      if (rect.height > 0) return rect;
    }
  }

  return undefined;
}

export function useEditorChromeScroll(
  rootRef: RefObject<HTMLElement | null>,
  mode: HtmlEditorMode,
  enabled: boolean,
) {
  useEffect(() => {
    const root = rootRef.current;
    if (!root || !enabled || mode === "preview") return;

    const ownerDocument = root.ownerDocument;
    let frameId = 0;
    let wheelScrolling = false;

    const keepCaretVisible = () => {
      frameId = 0;
      if (wheelScrolling) return;

      const activeElement = ownerDocument.activeElement;
      if (!(activeElement instanceof HTMLElement) || !root.contains(activeElement)) {
        return;
      }
      const editable = activeElement.closest<HTMLElement>(
        mode === "rich" ? ".ProseMirror" : ".cm-content",
      );
      if (!editable || !root.contains(editable) || !editable.isContentEditable) return;

      const toolbar = root.querySelector<HTMLElement>(".document-editor-toolbar");
      if (!toolbar) return;
      const toolbarStyle = getComputedStyle(toolbar);
      if (toolbarStyle.position !== "absolute") return;

      const scroller = mode === "rich"
        ? editable
        : editable.closest<HTMLElement>(".cm-scroller");
      if (!scroller) return;
      const toolbarRect = toolbar.getBoundingClientRect();
      const scrollerRect = scroller.getBoundingClientRect();
      if (toolbarRect.height <= 0 || scrollerRect.height <= 0) return;

      const toolbarGap = Math.max(
        Number.parseFloat(getComputedStyle(root).getPropertyValue("--document-toolbar-gap")) || 0,
        Number.parseFloat(toolbarStyle.marginBottom) || 0,
      );
      let safeTop = Math.max(
        scrollerRect.top,
        toolbarRect.bottom + toolbarGap,
      );
      if (mode === "raw") {
        const formatToolbar = editable
          .closest(".html-editor__code")
          ?.querySelector<HTMLElement>(".html-editor__code-toolbar");
        if (formatToolbar && getComputedStyle(formatToolbar).visibility !== "hidden") {
          const formatRect = formatToolbar.getBoundingClientRect();
          if (formatRect.height > 0) safeTop = Math.max(safeTop, formatRect.bottom);
        }
      }

      const caretRect = getCaretRect(editable, mode);
      if (caretRect && safeTop < scrollerRect.bottom && caretRect.top < safeTop - 0.5) {
        scroller.scrollTop = Math.max(0, scroller.scrollTop - (safeTop - caretRect.top));
      }
    };

    const schedule = () => {
      if (!wheelScrolling && !frameId) {
        frameId = window.requestAnimationFrame(keepCaretVisible);
      }
    };
    const resumeCaretTracking = () => {
      wheelScrolling = false;
    };
    const onFocusIn = () => {
      resumeCaretTracking();
      schedule();
    };
    const onKeyUp = (event: KeyboardEvent) => {
      if (!event.isComposing && caretNavigationKeys.has(event.key)) schedule();
    };
    const onWheel = () => {
      // CodeMirror can rebuild its native selection while virtualizing a wheel scroll.
      // Resume only on a new editing interaction so reading never pulls the caret back.
      wheelScrolling = true;
      window.cancelAnimationFrame(frameId);
      frameId = 0;
    };

    ownerDocument.addEventListener("selectionchange", schedule);
    root.addEventListener("focusin", onFocusIn);
    root.addEventListener("keydown", resumeCaretTracking);
    root.addEventListener("keyup", onKeyUp);
    root.addEventListener("pointerdown", resumeCaretTracking);
    root.addEventListener("wheel", onWheel, { passive: true });
    return () => {
      ownerDocument.removeEventListener("selectionchange", schedule);
      root.removeEventListener("focusin", onFocusIn);
      root.removeEventListener("keydown", resumeCaretTracking);
      root.removeEventListener("keyup", onKeyUp);
      root.removeEventListener("pointerdown", resumeCaretTracking);
      root.removeEventListener("wheel", onWheel);
      window.cancelAnimationFrame(frameId);
    };
  }, [rootRef, mode, enabled]);
}
