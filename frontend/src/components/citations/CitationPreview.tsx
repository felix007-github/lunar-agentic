import { useLayoutEffect, useMemo, useRef } from "react";
import { LunarEditor } from "../../editor/components/lunar-editor";
import { prepareCitationEditorContent } from "./citation-editor-content";

export function CitationPreview({
  html,
  selectedId,
  onSelect,
}: {
  html: string;
  selectedId?: string;
  onSelect: (id: string) => void;
}) {
  const preview = useRef<HTMLDivElement>(null);
  const content = useMemo(() => prepareCitationEditorContent(html), [html]);

  useLayoutEffect(() => {
    const marks = Array.from(preview.current?.querySelectorAll<HTMLElement>("[data-citation-id]") ?? []);
    for (const mark of marks) {
      mark.toggleAttribute("data-citation-focus", mark.dataset.citationId === selectedId);
    }
    marks.find(mark => mark.dataset.citationId === selectedId)
      ?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [content, selectedId]);

  return (
    <div
      ref={preview}
      className="citation-file-preview"
      role="region"
      aria-label="HTML 原文预览"
      onClick={event => {
        if (!(event.target instanceof Element)) return;
        const mark = event.target.closest<HTMLElement>("[data-citation-id]");
        if (mark?.dataset.citationId) onSelect(mark.dataset.citationId);
      }}
    >
      <LunarEditor
        content={content}
        readonly
        className="html-editor-host--hide-section-tags"
      />
    </div>
  );
}
