import { useEffect, useRef, type RefObject } from "react";
import type { LunarEditorApi } from "@/editor/components/types";
import { findContractCitationRange, type ContractCitation } from "@/models/contract-citation";

type RevealingEditor = Pick<LunarEditorApi, "revealTarget">;

export function useRevealContractCitation(
  editorRef: RefObject<RevealingEditor | null>,
  citation: ContractCitation | undefined,
  revision: number | string,
) {
  const revealed = useRef<{ editor: RevealingEditor; citation: ContractCitation }>(undefined);

  useEffect(() => {
    if (!citation) return;
    let active = true;
    const frame = window.requestAnimationFrame(() => {
      const editor = editorRef.current;
      if (!editor || (revealed.current?.editor === editor && revealed.current.citation === citation)) return;
      void editor.revealTarget(root => active ? findContractCitationRange(root, citation) : undefined).then(found => {
        if (active && found) revealed.current = { editor, citation };
      }).catch(() => undefined);
    });
    return () => {
      active = false;
      window.cancelAnimationFrame(frame);
    };
  }, [citation, editorRef, revision]);
}
