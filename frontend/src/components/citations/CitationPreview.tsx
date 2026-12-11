import { useLayoutEffect, useMemo, useRef } from "react";
import type { LunarEditorApi } from "@/editor/components/types";
import { useRevealContractCitation } from "@/hooks/editor/useRevealContractCitation";
import type { ContractCitation } from "@/models/contract-citation";
import { LunarEditor } from "../../editor/components/lunar-editor";
import { prepareCitationEditorContent } from "./citation-editor-content";

export function CitationPreview({
  html,
  selectedId,
  onSelect,
  contractCitation,
}: {
  html: string;
  selectedId?: string;
  onSelect: (id: string) => void;
  contractCitation?: ContractCitation;
}) {
  const preview = useRef<HTMLDivElement>(null);
  const editor = useRef<LunarEditorApi>(null);
  const content = useMemo(() => prepareCitationEditorContent(html), [html]);
  useRevealContractCitation(editor, contractCitation, content);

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
        ref={editor}
        content={content}
        readonly
        className="html-editor-host--hide-section-tags"
      />
    </div>
  );
}
