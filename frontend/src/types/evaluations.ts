export type EvaluationVariant = { modelId: string; prompt: string; strategyId: string };
export type EvaluationModel = { id: string; label: string; model: string; revision: string; configured: boolean; fingerprint: string };
export type EvaluationCase = { id: string; title: string; input: unknown; checks: unknown[] };
export type EvaluationDataset = { id: string; title: string; version: string; hash: string; cases: EvaluationCase[] };
export type EvaluationExecutor = {
  online?: boolean; error?: string; schemaVersion?: string; fingerprint: string;
  models: EvaluationModel[]; strategies: { id: string; label: string; maxCalls: number }[];
  maxPromptChars: number; timeoutSeconds: number;
  parameters: { transportRetries: number; temperature: number | null; seed: number | null };
};
export type EvaluationCatalog = {
  schemaVersion: 'agent-evaluation/v1'; datasets: EvaluationDataset[];
  evaluator: { version: string; fingerprint: string }; executor: Partial<EvaluationExecutor> & { online: boolean; error?: string };
  limits: { maxCalls: number; maxRepetitions: number; maxPromptChars: number };
  defaults: { datasetId: string; baseline: EvaluationVariant; candidate: EvaluationVariant; repetitions: number };
};
export type EvaluationError = { code: string; message: string };
export type EvaluationMetrics = { modelCalls: number | null; elapsedMs?: number | null; inputTokens: number | null; outputTokens: number | null; totalTokens: number | null; cost: null };
export type EvaluationAttempt = {
  index: number; stage: string; status: string; startedAt: string; elapsedMs: number;
  messages: unknown; output: { text: string; truncated: boolean; originalCharacters: number; sha256: string } | null;
  usage: { inputTokens: number | null; outputTokens: number | null; totalTokens: number | null } | null;
};
export type EvaluationExecution = {
  executionId: string; caseId: string; inputHash: string; executorFingerprint: string; modelFingerprint: string; status: string;
  summary: { title?: string; overview: string; keyPoints: string[] } | null;
  attempts: EvaluationAttempt[]; metrics: EvaluationMetrics; error?: EvaluationError;
};
export type EvaluationArm = {
  status: string; reservedCalls: number; execution: EvaluationExecution | null;
  evaluation: { passed: boolean; score: number; checks: { id: string; label: string; passed: boolean; critical: boolean; evidence: unknown }[] } | null;
  error?: EvaluationError;
};
export type EvaluationPair = {
  id: string; caseId: string; title: string; repeat: number; inputHash: string; input: unknown;
  order: ('baseline' | 'candidate')[]; baseline: EvaluationArm; candidate: EvaluationArm;
  comparison: { status: 'improved' | 'regressed' | 'tied' | 'incomplete'; scoreDelta: number | null; criticalRegressions: string[] };
};
export type EvaluationSummaryArm = Omit<EvaluationMetrics, 'elapsedMs'> & { passRate: number | null; meanScore: number | null; meanElapsedMs: number | null };
export type EvaluationSummary = {
  totalPairs: number; validPairs: number; improved: number; regressed: number; tied: number; failedPairs: number; pendingPairs: number; criticalRegressions: number;
  baseline: EvaluationSummaryArm; candidate: EvaluationSummaryArm;
  conclusion: 'improved' | 'regressed' | 'tied' | 'incomplete' | 'not_started'; qualityConclusion: 'not_established'; limitation: string;
};
export type EvaluationRun = {
  schemaVersion: 'agent-evaluation/v1'; id: string; requestId: string; revision: number; createdAt: string; startedAt?: string; finishedAt?: string;
  status: 'queued' | 'running' | 'completed' | 'failed' | 'cancelled' | 'interrupted'; stage: string; configFingerprint: string;
  dataset: EvaluationDataset; evaluator: { version: string; fingerprint: string }; executor: EvaluationExecutor;
  baseline: EvaluationVariant & { promptHash: string; model: EvaluationModel }; candidate: EvaluationVariant & { promptHash: string; model: EvaluationModel };
  repetitions: number; budget: { maxCalls: number; knownModelCalls: number; unknownCallUpperBound: number; reservedCalls: number };
  pairs: EvaluationPair[]; summary: EvaluationSummary; error?: EvaluationError;
};
export type EvaluationRunItem = Pick<EvaluationRun, 'id' | 'requestId' | 'createdAt' | 'status' | 'stage'> & Partial<Pick<EvaluationRun, 'dataset' | 'summary'>>;
