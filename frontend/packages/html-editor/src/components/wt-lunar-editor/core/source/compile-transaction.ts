import type { EditorState, Transaction } from 'prosemirror-state';
import { getReviewOperationSteps } from '../review/review-operation-step';
import { compileSourceReviewTransaction } from './review-compiler';
import {
  getLunarSourceState,
  setLunarSourceCompileFailure,
} from './source-map-plugin';
import { getSourceMutationSteps } from './source-mutation-step';
import { compileSourceRangeFallback } from './source-range-fallback';
import { compileSourceStructuralTransaction } from './structural-compiler';
import { compileSourceUnitTransaction } from './source-unit-compiler';

export function compileLunarSourceTransaction(
  state: EditorState,
  transaction: Transaction,
) {
  const sourceState = getLunarSourceState(state);
  if (!sourceState || !transaction.docChanged || getSourceMutationSteps(transaction.steps).length) {
    return transaction;
  }
  if (sourceState.status !== 'synchronized') {
    return setLunarSourceCompileFailure(transaction, {
      code: 'source-state-not-synchronized',
      message: `Source transaction compilation is disabled while state is ${sourceState.status}.`,
    });
  }

  const reviewSteps = getReviewOperationSteps(transaction);
  const reviewStep = reviewSteps[reviewSteps.length - 1];
  let reviewFailure: ReturnType<typeof compileSourceReviewTransaction> | undefined;
  if (reviewStep?.direction === 'apply') {
    reviewFailure = compileSourceReviewTransaction(
      transaction,
      sourceState.document,
      sourceState.sourceMap,
      reviewStep.operation.operationId,
      reviewStep.sourceTargets,
    );
    if (reviewFailure.kind === 'compiled') {
      return reviewFailure.transaction;
    }
  } else {
    const sourceUnitResult = compileSourceUnitTransaction(
      transaction,
      sourceState.document,
      sourceState.sourceMap,
    );
    if (sourceUnitResult.kind === 'compiled') {
      return sourceUnitResult.transaction;
    }
    const rangeResult = compileSourceRangeFallback(
      transaction,
      sourceState.document,
      sourceState.sourceMap,
    );
    if (rangeResult.kind !== 'unsupported') {
      return rangeResult.transaction;
    }
  }

  const structuralResult = compileSourceStructuralTransaction(
    transaction,
    sourceState.document,
    sourceState.sourceMap,
    { operationId: reviewStep?.operation.operationId },
  );
  return structuralResult.kind === 'unsupported'
    ? setLunarSourceCompileFailure(structuralResult.transaction, {
      code: reviewFailure?.kind === 'unsupported' ? reviewFailure.code : structuralResult.code,
      message: reviewFailure?.kind === 'unsupported' ? reviewFailure.message : structuralResult.message,
    })
    : structuralResult.transaction;
}
