import { z } from "zod";

export const CONSOLIDATION_VALIDATION_PROTOCOL =
  "document-validation/v1" as const;

const boundedId = z.string().trim().min(1).max(256);
const boundedName = z.string().trim().min(1).max(512);
const boundedText = z.string().trim().min(1).max(30_000);
const validationStatusSchema = z.enum([
  "verified",
  "needs-review",
  "mismatch",
  "missing",
]);
const severitySchema = z.enum(["error", "warning"]);

const skillTextFileSchema = z
  .object({
    name: boundedName,
    content: z.string().max(20_000),
  })
  .strict();

const validationRuleSchema = z
  .object({
    id: boundedId,
    title: boundedName,
    severity: severitySchema,
    instruction: boundedText,
  })
  .strict();

const evidenceMarkerSchema = z
  .object({
    anchorId: z.string().max(512),
    text: z.string().max(10_000),
    action: z.string().max(128),
    amendmentType: z.string().max(128),
    sourceProvision: z.string().max(2_000),
    targetProvision: z.string().max(2_000),
    effectiveDate: z.string().max(128),
    effectiveDateStatus: z.string().max(128),
  })
  .strict();

const validationEvidenceSchema = z
  .object({
    amendmentId: boundedId,
    amendmentType: z.enum(["insert", "delete", "replace", "amend"]),
    instruction: z.string().max(20_000),
    sourceText: z.string().max(20_000),
    sourceFound: z.boolean(),
    targetMarkers: z.array(evidenceMarkerSchema).max(100),
  })
  .strict();

export const consolidationValidationRequestSchema = z
  .object({
    protocolVersion: z.literal(CONSOLIDATION_VALIDATION_PROTOCOL),
    requestId: boundedId,
    documentId: boundedId,
    userPrompt: z.string().trim().min(1).max(4_000).optional(),
    skill: z
      .object({
        id: boundedId,
        name: boundedName,
        version: z.string().trim().min(1).max(128),
        instructions: z.string().max(30_000),
        rules: z.array(validationRuleSchema).min(1).max(20),
        references: z.array(skillTextFileSchema).max(20),
        examples: z.array(skillTextFileSchema).max(20),
      })
      .strict(),
    items: z.array(validationEvidenceSchema).min(1).max(10),
  })
  .strict()
  .superRefine((request, context) => {
    const ruleIds = request.skill.rules.map((rule) => rule.id);
    if (new Set(ruleIds).size !== ruleIds.length) {
      context.addIssue({
        code: "custom",
        path: ["skill", "rules"],
        message: "Rule IDs must be unique.",
      });
    }
    const amendmentIds = request.items.map((item) => item.amendmentId);
    if (new Set(amendmentIds).size !== amendmentIds.length) {
      context.addIssue({
        code: "custom",
        path: ["items"],
        message: "Amendment IDs must be unique within a batch.",
      });
    }
  });

const providerCheckSchema = z
  .object({
    ruleId: boundedId,
    status: validationStatusSchema,
    summary: boundedText,
    confidence: z.number().min(0).max(1).optional(),
    targetAnchorIds: z.array(z.string().trim().min(1).max(512)).max(100).optional(),
  })
  .strict();

const providerResultItemSchema = z
  .object({
    amendmentId: boundedId,
    checks: z.array(providerCheckSchema).min(1).max(20),
  })
  .strict();

export const consolidationValidationProviderResultSchema = z
  .object({
    results: z.array(providerResultItemSchema).min(1).max(10),
  })
  .strict();

export const consolidationValidationResponseSchema =
  consolidationValidationProviderResultSchema.extend({
    protocolVersion: z.literal(CONSOLIDATION_VALIDATION_PROTOCOL),
    requestId: boundedId,
  });

export type ConsolidationValidationRequest = z.infer<
  typeof consolidationValidationRequestSchema
>;
export type ConsolidationValidationProviderResult = z.infer<
  typeof consolidationValidationProviderResultSchema
>;
export type ConsolidationValidationResponse = z.infer<
  typeof consolidationValidationResponseSchema
>;

export class ConsolidationValidationContractError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ConsolidationValidationContractError";
  }
}

export function createConsolidationValidationResponse(
  request: ConsolidationValidationRequest,
  providerValue: unknown,
): ConsolidationValidationResponse {
  const result = consolidationValidationProviderResultSchema.parse(providerValue);
  const expectedAmendmentIds = new Set(
    request.items.map((item) => item.amendmentId),
  );
  const expectedRuleIds = new Set(request.skill.rules.map((rule) => rule.id));
  const returnedAmendmentIds = new Set<string>();

  for (const item of result.results) {
    if (!expectedAmendmentIds.has(item.amendmentId)) {
      throw new ConsolidationValidationContractError(
        "The validation provider returned an unknown amendment ID.",
      );
    }
    if (returnedAmendmentIds.has(item.amendmentId)) {
      throw new ConsolidationValidationContractError(
        "The validation provider returned a duplicate amendment ID.",
      );
    }
    returnedAmendmentIds.add(item.amendmentId);
    const returnedRuleIds = new Set<string>();
    const evidenceItem = request.items.find(
      (candidate) => candidate.amendmentId === item.amendmentId,
    );
    const knownTargetAnchorIds = new Set(
      evidenceItem?.targetMarkers.map((marker) => marker.anchorId) ?? [],
    );
    for (const check of item.checks) {
      if (!expectedRuleIds.has(check.ruleId)) {
        throw new ConsolidationValidationContractError(
          "The validation provider returned an unknown rule ID.",
        );
      }
      if (returnedRuleIds.has(check.ruleId)) {
        throw new ConsolidationValidationContractError(
          "The validation provider returned a duplicate rule ID.",
        );
      }
      returnedRuleIds.add(check.ruleId);
      if (
        check.targetAnchorIds?.some(
          (anchorId) => !knownTargetAnchorIds.has(anchorId),
        )
      ) {
        throw new ConsolidationValidationContractError(
          "The validation provider returned an unknown target anchor ID.",
        );
      }
    }
    if (returnedRuleIds.size !== expectedRuleIds.size) {
      throw new ConsolidationValidationContractError(
        "The validation provider omitted one or more rule results.",
      );
    }
  }
  if (returnedAmendmentIds.size !== expectedAmendmentIds.size) {
    throw new ConsolidationValidationContractError(
      "The validation provider omitted one or more amendments.",
    );
  }

  return {
    protocolVersion: CONSOLIDATION_VALIDATION_PROTOCOL,
    requestId: request.requestId,
    results: result.results,
  };
}
