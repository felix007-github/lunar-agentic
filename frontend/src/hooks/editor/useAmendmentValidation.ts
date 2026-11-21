import type { HtmlEditorElement } from "@/components/editor/HtmlEditor";
import { WtNotificationService } from "@mache-hangar/components/react";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { extractTargetAmendments } from "../../models/editor/amendments";
import {
  createAiValidationRequest,
  createPendingAiChecks,
  createValidationEvidence,
  defaultValidationSkill,
  getValidationStatus,
  isAiValidationConfigured,
  mergeAiValidation,
  parseValidationSkillFiles,
  requestAiValidation,
  runLocalValidation,
  type AmendmentValidationResult,
} from "../../models/editor/validation";

const aiValidationBatchSize = 8;
const aiValidationConcurrency = 2;

type UseAmendmentValidationOptions = Readonly<{
  editorRef: RefObject<HtmlEditorElement | null>;
  sourceHtml: string;
  targetHtml: string;
}>;

export function useAmendmentValidation({
  editorRef,
  sourceHtml,
  targetHtml,
}: UseAmendmentValidationOptions) {
  const validationAbortRef = useRef<AbortController | undefined>(undefined);
  const [validationSkill, setValidationSkill] = useState(
    defaultValidationSkill,
  );
  const [validationResults, setValidationResults] = useState<
    ReadonlyMap<string, AmendmentValidationResult>
  >(new Map());
  const [validatingIds, setValidatingIds] = useState<ReadonlySet<string>>(
    new Set(),
  );

  useEffect(
    () => () => {
      validationAbortRef.current?.abort();
    },
    [],
  );

  const finishValidationIds = useCallback((amendmentIds: readonly string[]) => {
    setValidatingIds((current) => {
      const next = new Set(current);
      amendmentIds.forEach((amendmentId) => next.delete(amendmentId));
      return next;
    });
  }, []);

  const runValidation = useCallback(
    async (requestedIds?: readonly string[], userPrompt?: string) => {
      if (validatingIds.size) {
        return;
      }
      validationAbortRef.current?.abort();
      const controller = new AbortController();
      validationAbortRef.current = controller;

      try {
        const currentTargetHtml =
          (await editorRef.current?.getHtml()) || targetHtml;
        const requestedIdSet = requestedIds?.length
          ? new Set(requestedIds)
          : undefined;
        const amendments = extractTargetAmendments(currentTargetHtml).filter(
          (amendment) => !requestedIdSet || requestedIdSet.has(amendment.id),
        );
        if (!amendments.length) {
          throw new Error("No matching source amendments were found to validate.");
        }

        const evidence = amendments.map((amendment) =>
          createValidationEvidence(sourceHtml, currentTargetHtml, amendment),
        );
        const localResults = new Map(
          evidence.map((item) => [
            item.amendmentId,
            runLocalValidation(validationSkill, item),
          ]),
        );
        const amendmentIds = evidence.map((item) => item.amendmentId);
        setValidatingIds(new Set(amendmentIds));

        const aiRules = validationSkill.rules.filter(
          (rule) => rule.engine === "ai",
        );
        const aiConfigured = isAiValidationConfigured();
        const pendingSummary = aiConfigured
          ? "AI semantic validation is running."
          : "AI endpoint is not configured; manual review is required.";
        setValidationResults((current) => {
          const next = new Map(current);
          localResults.forEach((result, amendmentId) => {
            const checks = [
              ...result.checks,
              ...createPendingAiChecks(validationSkill, pendingSummary),
            ];
            next.set(amendmentId, {
              ...result,
              checks,
              status: getValidationStatus(checks),
            });
          });
          return next;
        });

        if (!aiRules.length || !aiConfigured) {
          if (aiRules.length && !aiConfigured) {
            WtNotificationService.warning(
              "Local rules completed. Configure VITE_AI_VALIDATION_ENDPOINT (or VITE_AI_EDITOR_ENDPOINT) to run semantic checks.",
            );
          }
          finishValidationIds(amendmentIds);
          return;
        }

        const batches = Array.from(
          { length: Math.ceil(evidence.length / aiValidationBatchSize) },
          (_, index) =>
            evidence.slice(
              index * aiValidationBatchSize,
              (index + 1) * aiValidationBatchSize,
            ),
        );
        let nextBatchIndex = 0;
        const runWorker = async () => {
          while (nextBatchIndex < batches.length && !controller.signal.aborted) {
            const batch = batches[nextBatchIndex];
            nextBatchIndex += 1;
            const batchIds = batch.map((item) => item.amendmentId);
            try {
              const request = createAiValidationRequest(
                validationSkill,
                batch,
                userPrompt,
              );
              const response = await requestAiValidation(
                request,
                controller.signal,
              );
              setValidationResults((current) => {
                const next = new Map(current);
                batchIds.forEach((amendmentId) => {
                  const localResult = localResults.get(amendmentId);
                  if (localResult) {
                    next.set(
                      amendmentId,
                      mergeAiValidation(validationSkill, localResult, response),
                    );
                  }
                });
                return next;
              });
            } catch (error) {
              if (controller.signal.aborted) {
                return;
              }
              const message =
                error instanceof Error ? error.message : "AI validation failed.";
              setValidationResults((current) => {
                const next = new Map(current);
                batchIds.forEach((amendmentId) => {
                  const localResult = localResults.get(amendmentId);
                  if (!localResult) {
                    return;
                  }
                  const checks = [
                    ...localResult.checks,
                    ...createPendingAiChecks(
                      validationSkill,
                      `AI check unavailable: ${message}`,
                    ),
                  ];
                  next.set(amendmentId, {
                    ...localResult,
                    checks,
                    status: getValidationStatus(checks),
                  });
                });
                return next;
              });
            } finally {
              finishValidationIds(batchIds);
            }
          }
        };
        await Promise.all(
          Array.from(
            { length: Math.min(aiValidationConcurrency, batches.length) },
            () => runWorker(),
          ),
        );
      } catch (error) {
        if (!controller.signal.aborted) {
          const message =
            error instanceof Error ? error.message : "Validation failed.";
          WtNotificationService.error(message);
        }
      } finally {
        if (validationAbortRef.current === controller) {
          validationAbortRef.current = undefined;
        }
      }
    },
    [
      editorRef,
      finishValidationIds,
      sourceHtml,
      targetHtml,
      validatingIds.size,
      validationSkill,
    ],
  );

  const uploadValidationSkill = useCallback(async (files: FileList) => {
    try {
      const nextSkill = await parseValidationSkillFiles(files);
      validationAbortRef.current?.abort();
      setValidationSkill(nextSkill);
      setValidationResults(new Map());
      setValidatingIds(new Set());
      WtNotificationService.success(
        `${nextSkill.name} ${nextSkill.version} loaded (${nextSkill.rules.length} rules).`,
      );
    } catch (error) {
      const message =
        error instanceof Error
          ? error.message
          : "Validation Skill upload failed.";
      WtNotificationService.error(message);
    }
  }, []);

  return {
    runValidation,
    uploadValidationSkill,
    validatingIds,
    validationResults,
  } as const;
}
