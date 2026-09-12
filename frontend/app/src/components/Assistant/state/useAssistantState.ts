import type { AiEditPreviewSnapshot } from "@lpcp/html-editor/core";
import { useCallback, useState } from "react";

function createEmptyPreview(): AiEditPreviewSnapshot {
  return { stale: false };
}

export function useAssistantState() {
  const [preview, setPreview] = useState<AiEditPreviewSnapshot>(
    createEmptyPreview,
  );

  const resetPreview = useCallback(() => {
    setPreview(createEmptyPreview());
  }, []);

  return {
    hasPendingPreview: Boolean(preview.preview),
    onPreviewChange: setPreview,
    preview,
    resetPreview,
  } as const;
}
