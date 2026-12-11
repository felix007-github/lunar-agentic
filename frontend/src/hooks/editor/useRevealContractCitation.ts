import { useEffect, useRef, type RefObject } from "react";
import type { LunarEditorApi } from "@/editor/components/types";
import { findContractCitationElement, type ContractCitation } from "@/models/contract-citation";

type RevealingEditor = Pick<LunarEditorApi, "revealTarget">;

export function useRevealContractCitation(
  editorRef: RefObject<RevealingEditor | null>,
  citation: ContractCitation | undefined,
  revision: number | string,
) {
  const revealed = useRef<{ editor: RevealingEditor; citation: ContractCitation }>(undefined);

  useEffect(() => {
    if (!citation) return;
    const frame = window.requestAnimationFrame(() => {
      const editor = editorRef.current;
      if (!editor || (revealed.current?.editor === editor && revealed.current.citation === citation)) return;
      void editor.revealTarget(root => findContractCitationElement(root, citation)).then(found => {
        if (found) revealed.current = { editor, citation };
      }).catch(() => undefined);
    });
    return () => window.cancelAnimationFrame(frame);
  }, [citation, editorRef, revision]);
}
