import type { Node as ProseMirrorNode, Schema } from 'prosemirror-model';
import type { Transaction } from 'prosemirror-state';
import { Step, StepResult, type Mappable } from 'prosemirror-transform';
import type { LunarReviewSourceTarget } from '../source/review-compiler';
import type { ReviewOperation } from './review-operation';

export type ReviewOperationStepDirection = 'apply' | 'revert';

const reviewOperationStepJsonId = 'lunarReviewOperation';

export class ReviewOperationStep extends Step {
  constructor(
    readonly operation: ReviewOperation,
    readonly direction: ReviewOperationStepDirection = 'apply',
    readonly sourceTargets: readonly LunarReviewSourceTarget[] = [],
  ) {
    super();
  }

  apply(doc: ProseMirrorNode) {
    return StepResult.ok(doc);
  }

  invert(_doc: ProseMirrorNode) {
    return new ReviewOperationStep(
      this.operation,
      this.direction === 'apply' ? 'revert' : 'apply',
      this.sourceTargets,
    );
  }

  map(_mapping: Mappable) {
    return this;
  }

  toJSON() {
    return {
      stepType: reviewOperationStepJsonId,
      operation: this.operation,
      direction: this.direction,
      sourceTargets: this.sourceTargets,
    };
  }

  static fromJSON(
    _schema: Schema,
    value: {
      operation: ReviewOperation;
      direction?: ReviewOperationStepDirection;
      sourceTargets?: readonly LunarReviewSourceTarget[];
    },
  ) {
    return new ReviewOperationStep(
      value.operation,
      value.direction === 'revert' ? 'revert' : 'apply',
      value.sourceTargets || [],
    );
  }
}

Step.jsonID(reviewOperationStepJsonId, ReviewOperationStep);

export function addReviewOperationStep(
  transaction: Transaction,
  operation: ReviewOperation,
  sourceTargets: readonly LunarReviewSourceTarget[] = [],
) {
  return transaction.step(new ReviewOperationStep(operation, 'apply', sourceTargets));
}

export function getReviewOperationSteps(transaction: Transaction) {
  return transaction.steps.filter(
    (step): step is ReviewOperationStep => step instanceof ReviewOperationStep,
  );
}
