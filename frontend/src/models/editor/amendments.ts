import {
  getChangeId,
  parseChangeAnnotation,
  type ChangeAnnotation,
} from "../../utils/editor/change-annotation";

export type SourceAmendmentType = "insert" | "delete" | "replace" | "amend";

export type SourceAmendment = Readonly<{
  id: string;
  source?: string;
  sourceProvision?: string;
  targetAnchorIds: readonly string[];
  targetProvision?: string;
  text: string;
  type: SourceAmendmentType;
}>;

export type SourceAmendmentFocusRequest = Readonly<{
  linkId: string;
  requestId: number;
  targetAnchorId?: string;
}>;

function normalizeText(value: unknown) {
  return typeof value === "string" ? value.replace(/\s+/g, " ").trim() : "";
}

function getAmendmentType(
  annotation: ChangeAnnotation,
  note: string,
): SourceAmendmentType {
  const hint = `${normalizeText(annotation.amendment_type)} ${normalizeText(
    annotation.action,
  )} ${note}`;

  if (/\b(substitut|replac)/i.test(hint)) {
    return "replace";
  }
  if (/\b(delet|remov|omit|repeal)/i.test(hint)) {
    return "delete";
  }
  if (/\b(insert|add|addition)/i.test(hint)) {
    return "insert";
  }
  return "amend";
}

export function extractTargetAmendments(html: string): SourceAmendment[] {
  const parsedDocument = new DOMParser().parseFromString(html, "text/html");
  const amendmentsByLinkId = new Map<string, SourceAmendment>();

  parsedDocument
    .querySelectorAll('[data-type="changedText"]')
    .forEach((marker) => {
      const annotation = parseChangeAnnotation(marker);
      const linkId = getChangeId(annotation);
      if (!linkId) {
        return;
      }

      const anchorId = marker.getAttribute("id")?.trim() || linkId;
      const existing = amendmentsByLinkId.get(linkId);
      if (existing) {
        if (!existing.targetAnchorIds.includes(anchorId)) {
          amendmentsByLinkId.set(linkId, {
            ...existing,
            targetAnchorIds: [...existing.targetAnchorIds, anchorId],
          });
        }
        return;
      }

      const note = normalizeText(annotation.note) || linkId;
      amendmentsByLinkId.set(linkId, {
        id: linkId,
        source: normalizeText(annotation.source) || undefined,
        sourceProvision:
          normalizeText(annotation.source_provision) || undefined,
        targetAnchorIds: [anchorId],
        targetProvision:
          normalizeText(annotation.target_provision) || undefined,
        text: note,
        type: getAmendmentType(annotation, note),
      });
    });

  return Array.from(amendmentsByLinkId.values());
}

export function updateTargetAmendmentNote(
  html: string,
  amendmentId: string,
  note: string,
) {
  const parsedDocument = new DOMParser().parseFromString(html, "text/html");
  let updatedMarkerCount = 0;

  parsedDocument
    .querySelectorAll('[data-type="changedText"]')
    .forEach((marker) => {
      const annotation = parseChangeAnnotation(marker);
      if (getChangeId(annotation) !== amendmentId) {
        return;
      }

      const annotationAttribute = marker.hasAttribute("data-anno")
        ? "data-anno"
        : "data-anna";
      marker.setAttribute(
        annotationAttribute,
        JSON.stringify({ ...annotation, note }),
      );
      updatedMarkerCount += 1;
    });

  if (!updatedMarkerCount) {
    return { html, updatedMarkerCount } as const;
  }

  const doctype = parsedDocument.doctype
    ? `<!DOCTYPE ${parsedDocument.doctype.name}>\n`
    : "";
  return {
    html: `${doctype}${parsedDocument.documentElement.outerHTML}`,
    updatedMarkerCount,
  } as const;
}
