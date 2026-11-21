export type EditorSelectionContext = Readonly<{
  label?: string;
  text: string;
}>;

export type EditorNodeSelectionContextResolution = Readonly<{
  context?: EditorSelectionContext;
  matched: boolean;
}>;

function normalizeSelectionText(value: string) {
  return value.replace(/\s+/g, " ").trim();
}

export function isSelectionInsideEditor(
  selection: Selection | null | undefined,
  editorRoot: HTMLElement | null | undefined,
) {
  return Boolean(
    selection &&
    editorRoot &&
    selection.anchorNode &&
    selection.focusNode &&
    editorRoot.contains(selection.anchorNode) &&
    editorRoot.contains(selection.focusNode),
  );
}

export function getEditorSelectionContext(
  selection: Selection | null | undefined,
  editorRoot: HTMLElement | null | undefined,
): EditorSelectionContext | undefined {
  if (
    !isSelectionInsideEditor(selection, editorRoot) ||
    !selection ||
    selection.isCollapsed
  ) {
    return undefined;
  }
  const text = normalizeSelectionText(selection.toString());
  return text ? { text } : undefined;
}

export function resolveEditorNodeSelectionContext(
  eventTarget: EventTarget | null,
  editorRoot: HTMLElement | null | undefined,
): EditorNodeSelectionContextResolution {
  const target = eventTarget instanceof Element
    ? eventTarget
    : eventTarget instanceof Node
      ? eventTarget.parentElement
      : null;
  const labelElement = target?.closest<HTMLElement>(".data-type-tag");
  if (!labelElement || !editorRoot?.contains(labelElement)) {
    return { matched: false };
  }

  if (labelElement.getAttribute("aria-pressed") === "true") {
    return { matched: true };
  }

  const label = normalizeSelectionText(labelElement.textContent || "");
  const selectedNode = labelElement.closest<HTMLElement>("[data-type]");
  if (!selectedNode) {
    return {
      matched: true,
      context: label ? { label, text: label } : undefined,
    };
  }

  const contentClone = selectedNode.cloneNode(true) as HTMLElement;
  contentClone
    .querySelectorAll("[data-html-editor-artifact]")
    .forEach((artifact) => artifact.remove());
  const text = normalizeSelectionText(contentClone.textContent || "");
  return {
    matched: true,
    context: text || label
      ? { label: label || undefined, text: text || label }
      : undefined,
  };
}
