import { useMemo } from "react";
import type { SourceAmendment } from "../../models/editor/amendments";
import {
  getValidationStatus,
  type AmendmentValidationResult,
  type ValidationStatus,
} from "../../models/editor/validation";

const statusPresentation: Record<
  ValidationStatus,
  Readonly<{ background: string; border: string; color: string; label: string }>
> = {
  verified: {
    background: "#ecfdf3",
    border: "#75d6a4",
    color: "#067647",
    label: "✓ Verified",
  },
  "needs-review": {
    background: "#fffaeb",
    border: "#f6c86b",
    color: "#b54708",
    label: "! Review",
  },
  mismatch: {
    background: "#fef3f2",
    border: "#f7a8a1",
    color: "#b42318",
    label: "! Mismatch",
  },
  missing: {
    background: "#fef3f2",
    border: "#f7a8a1",
    color: "#b42318",
    label: "! Missing",
  },
};

function escapeCssIdentifier(value: string) {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(value);
  }
  return value.replace(/[^a-zA-Z0-9_-]/g, (character) =>
    `\\${character.codePointAt(0)?.toString(16) ?? ""} `,
  );
}

export function useTargetValidationStyles(
  amendments: readonly SourceAmendment[],
  validatingIds: ReadonlySet<string>,
  validationResults: ReadonlyMap<string, AmendmentValidationResult>,
) {
  return useMemo(() => {
    const rules: string[] = [];
    amendments.forEach((amendment) => {
      if (validatingIds.has(amendment.id)) {
        return;
      }
      const result = validationResults.get(amendment.id);
      if (!result) {
        return;
      }
      const nonVerifiedChecks = result.checks.filter(
        (check) => check.status !== "verified",
      );
      amendment.targetAnchorIds.forEach((anchorId) => {
        const relevantChecks = nonVerifiedChecks.filter(
          (check) =>
            !check.targetAnchorIds?.length ||
            check.targetAnchorIds.includes(anchorId),
        );
        const status = relevantChecks.length
          ? getValidationStatus(relevantChecks)
          : "verified";
        const presentation = statusPresentation[status];
        rules.push(`
.document-page__editor #${escapeCssIdentifier(anchorId)} {
  --document-node-validation-label: "${presentation.label}";
  --document-node-validation-color: ${presentation.color};
  --document-node-validation-border: ${presentation.border};
  --document-node-validation-background: ${presentation.background};
}`);
      });
    });
    return rules.join("\n");
  }, [amendments, validatingIds, validationResults]);
}
