export type ChangeAnnotation = Readonly<Record<string, unknown>>;

function normalizeAnnotationValue(value: unknown) {
  return typeof value === "string" ? value.trim() : "";
}

export function parseChangeAnnotation(marker: Element): ChangeAnnotation {
  const rawAnnotation =
    marker.getAttribute("data-anno") ?? marker.getAttribute("data-anna");
  if (!rawAnnotation) {
    return {};
  }

  try {
    const annotation: unknown = JSON.parse(rawAnnotation);
    return annotation !== null &&
      typeof annotation === "object" &&
      !Array.isArray(annotation)
      ? (annotation as ChangeAnnotation)
      : {};
  } catch {
    return {};
  }
}

export function getChangeId(annotation: ChangeAnnotation) {
  return (
    normalizeAnnotationValue(annotation.changeId) ||
    normalizeAnnotationValue(annotation.change_id)
  );
}

export function getTargetChangeId(marker: Element) {
  return getChangeId(parseChangeAnnotation(marker));
}
