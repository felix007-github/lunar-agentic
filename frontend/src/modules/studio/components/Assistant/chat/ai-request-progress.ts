export type AiRequestProgressStepId =
  | "server-response"
  | "read-context"
  | "resolve-scope"
  | "inspect-document"
  | "collect-candidates"
  | "collect-document-structure"
  | "plan-summary-chunks"
  | "summarize-document-chunk"
  | "reduce-document-summary"
  | "index-document"
  | "search-document"
  | "rebuild-context"
  | "generate-proposal"
  | "validate-preview";

export type AiRequestProgressStep = {
  id: AiRequestProgressStepId;
  label: string;
  detail?: string;
  completedItems?: number;
  totalItems?: number;
};

export function advanceAiRequestProgress(
  current: readonly AiRequestProgressStep[],
  next: AiRequestProgressStep,
): readonly AiRequestProgressStep[] {
  const existingIndex = current.findIndex((step) => step.id === next.id);
  if (existingIndex >= 0) {
    return [...current.slice(0, existingIndex), next];
  }
  return [...current, next];
}
