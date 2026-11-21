import {
  type Node as ProseMirrorNode,
  type Schema,
  type Transaction,
  Step,
  StepResult,
} from '@mache-hangar/lunar-editor-core/pm';
import type { LunarReviewSourceTarget } from '../../runtime/source/review-compiler';
import type { ReviewOperation } from './review-operation';
export type ReviewOperationStepDirection = 'apply' | 'revert';
const reviewOperationStepJsonId = 'lunarReviewOperation';
export class ReviewOperationStep extends Step {
  readonly operation: ReviewOperation;
  readonly direction: ReviewOperationStepDirection;
  readonly sourceTargets: readonly LunarReviewSourceTarget[];
  constructor(
    operation: ReviewOperation,
    direction: ReviewOperationStepDirection = 'apply',
    sourceTargets: readonly LunarReviewSourceTarget[] = []
  ) {
    super();
    this.operation = operation;
    this.direction = direction;
    this.sourceTargets = sourceTargets;
  }
  apply(doc: ProseMirrorNode) {
    return StepResult.ok(doc);
  }
  invert() {
    return new ReviewOperationStep(
      this.operation,
      this.direction === 'apply' ? 'revert' : 'apply',
      this.sourceTargets
    );
  }
  map() {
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
    }
  ) {
    return new ReviewOperationStep(
      value.operation,
      value.direction === 'revert' ? 'revert' : 'apply',
      value.sourceTargets || []
    );
  }
}
Step.jsonID(reviewOperationStepJsonId, ReviewOperationStep);
export function addReviewOperationStep(
  transaction: Transaction,
  operation: ReviewOperation,
  sourceTargets: readonly LunarReviewSourceTarget[] = []
) {
  return transaction.step(
    new ReviewOperationStep(operation, 'apply', sourceTargets)
  );
}
export function getReviewOperationSteps(transaction: Transaction) {
  return transaction.steps.filter(
    (step): step is ReviewOperationStep => step instanceof ReviewOperationStep
  );
}
