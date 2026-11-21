import type { ReviewChangeAction } from '../../runtime/utils/types';
import type { LunarReviewRange } from '../decorations/index';

export type ReviewOperation = {
  operationId: string;
  action: ReviewChangeAction;
  changeId?: string;
  changeIndex?: number;
  pairedChangeId?: string;
  pairedChangeIndex?: number;
  tag: 'add' | 'del';
};

type ReviewOperationTarget = LunarReviewRange & {
  action: ReviewChangeAction;
  changeId?: string;
  changeIndex?: number;
  pairedChangeId?: string;
  pairedChangeIndex?: number;
};

let reviewOperationSequence = 0;

function createReviewOperationId() {
  reviewOperationSequence += 1;
  return `lunar-review-${Date.now().toString(
    36
  )}-${reviewOperationSequence.toString(36)}`;
}

export function createReviewOperation(
  target: ReviewOperationTarget
): ReviewOperation {
  return {
    operationId: createReviewOperationId(),
    action: target.action,
    changeId: target.changeId,
    changeIndex:
      target.changeIndex !== undefined && target.changeIndex >= 0
        ? target.changeIndex
        : undefined,
    pairedChangeId: target.pairedChangeId,
    pairedChangeIndex:
      target.pairedChangeIndex !== undefined && target.pairedChangeIndex >= 0
        ? target.pairedChangeIndex
        : undefined,
    tag: target.tag,
  };
}
