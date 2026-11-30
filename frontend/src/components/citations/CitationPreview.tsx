import { useEffect, useRef } from "react";

export function CitationPreview({
  html,
  selectedId,
  onSelect,
}: {
  html: string;
  selectedId?: string;
  onSelect: (id: string) => void;
}) {
  const iframe = useRef<HTMLIFrameElement>(null);
  useEffect(() => {
    const frame = iframe.current;
    if (!frame) return;
    let unbind = () => {};
    const bind = () => {
      unbind();
      const document = frame.contentDocument;
      if (!document) return;
      const marks = [
        ...document.querySelectorAll<HTMLElement>("[data-citation-id]"),
      ];
      for (const mark of marks)
        mark.toggleAttribute(
          "data-citation-focus",
          mark.dataset.citationId === selectedId
        );
      marks
        .find((mark) => mark.dataset.citationId === selectedId)
        ?.scrollIntoView({ block: "center", behavior: "smooth" });
      const click = (event: MouseEvent) => {
        const target = event.target as HTMLElement | null;
        if (target?.closest?.("a")) event.preventDefault();
        const mark = target?.closest?.<HTMLElement>("[data-citation-id]");
        if (mark?.dataset.citationId) {
          event.preventDefault();
          onSelect(mark.dataset.citationId);
        }
      };
      document.addEventListener("click", click);
      unbind = () => document.removeEventListener("click", click);
    };
    frame.addEventListener("load", bind);
    if (frame.contentDocument?.readyState === "complete") bind();
    return () => {
      unbind();
      frame.removeEventListener("load", bind);
    };
  }, [selectedId, onSelect]);
  return (
    <iframe
      ref={iframe}
      title="HTML 原文预览"
      srcDoc={html}
      sandbox="allow-same-origin"
      referrerPolicy="no-referrer"
    />
  );
}
