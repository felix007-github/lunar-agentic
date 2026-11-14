import {
  type Fragment,
  type Node as ProseMirrorNode,
  closeHistory,
  type EditorState,
  type Transaction,
  type EditorView,
} from '@mache-hangar/lunar-editor-core/pm';
import type { ReviewChangeAction } from '../../runtime/utils/types';
import {
  getLunarReviewRanges,
  type LunarReviewRange,
} from '../decorations/index';
import { addReviewOperationStep } from './review-operation-step';
import {
  createReviewOperation,
  type ReviewOperation,
} from './review-operation';
import type { LunarReviewSourceTarget } from '../../runtime/source/index';

export * from './review-operation';
export * from './review-operation-step';

export type LunarReviewActionTarget = LunarReviewRange & {
  action: ReviewChangeAction;
};

export type LunarReviewClickTarget = LunarReviewActionTarget & {
  actionElement: HTMLElement;
  changeId?: string;
  changeIndex?: number;
  pairedChangeId?: string;
  pairedChangeIndex?: number;
};

export function resolveLunarReviewClickTarget(
  actionElement: HTMLElement,
  doc: ProseMirrorNode
): LunarReviewClickTarget | undefined {
  const action = actionElement.dataset.reviewAction;
  const actions = actionElement.closest<HTMLElement>(
    '[data-lunar-review-from]'
  );
  if ((action !== 'accept' && action !== 'reject') || !actions) {
    return undefined;
  }

  const from = Number(actions.dataset.lunarReviewFrom);
  const to = Number(actions.dataset.lunarReviewTo);
  const ranges = getLunarReviewRanges(doc);
  const index = ranges.findIndex(
    (item) => item.from === from && item.to === to
  );
  if (index < 0) {
    console.warn('[wt-lunar-editor] Failed to resolve review target index.', {
      from,
      to,
      action,
      rangeCount: ranges.length,
    });
    return undefined;
  }

  const range = ranges[index];
  const paired =
    range.tag === 'del'
      ? ranges[index + 1]?.tag === 'add' && ranges[index + 1].from === range.to
        ? ranges[index + 1]
        : undefined
      : ranges[index - 1]?.tag === 'del' && ranges[index - 1].to === range.from
      ? ranges[index - 1]
      : undefined;

  return {
    ...range,
    action,
    actionElement: actions,
    changeId: range.htmlAttrs.id || undefined,
    changeIndex: index,
    pairedChangeId: paired?.htmlAttrs.id || undefined,
    pairedChangeIndex: paired ? ranges.indexOf(paired) : undefined,
  };
}

function unwrapBlock(doc: ProseMirrorNode, from: number, to: number) {
  const node = doc.nodeAt(from);
  return node?.type.name === 'review_block' ||
    node?.type.name === 'review_add' ||
    node?.type.name === 'review_del'
    ? { from, to, content: node.content }
    : undefined;
}

export function createLunarReviewActionTransaction(
  state: EditorState,
  target: LunarReviewActionTarget,
  operation: ReviewOperation
): Transaction | undefined {
  const ranges = getLunarReviewRanges(state.doc);
  const targetIndex = ranges.findIndex(
    (range) => range.from === target.from && range.to === target.to
  );
  if (targetIndex < 0) {
    return undefined;
  }

  const selected = [ranges[targetIndex]];
  const previous = ranges[targetIndex - 1];
  const next = ranges[targetIndex + 1];
  if (target.tag === 'del' && next?.tag === 'add' && next.from === target.to) {
    selected.push(next);
  } else if (
    target.tag === 'add' &&
    previous?.tag === 'del' &&
    previous.to === target.from
  ) {
    selected.unshift(previous);
  }

  const operations = selected
    .map((range) => {
      const keep =
        target.action === 'accept' ? range.tag === 'add' : range.tag === 'del';
      return { keep, range };
    })
    .sort((left, right) => right.range.from - left.range.from);

  const sourceTargets: LunarReviewSourceTarget[] = [];
  let transaction = state.tr;
  operations.forEach(({ keep, range }) => {
    if (range.sourceKey) {
      sourceTargets.push({
        sourceKey: range.sourceKey,
        mode: keep ? 'unwrap' : 'remove',
      });
    }
    if (!keep) {
      transaction = transaction.delete(range.from, range.to);
      return;
    }

    const unwrapped = unwrapBlock(state.doc, range.from, range.to);
    if (unwrapped) {
      transaction = transaction.replaceWith(
        unwrapped.from,
        unwrapped.to,
        unwrapped.content as Fragment
      );
    }
  });

  if (!transaction.docChanged) {
    return undefined;
  }
  return closeHistory(
    addReviewOperationStep(transaction, operation, sourceTargets)
  );
}

export function applyLunarReviewAction(
  view: EditorView,
  target: LunarReviewClickTarget
) {
  const transaction = createLunarReviewActionTransaction(
    view.state,
    target,
    createReviewOperation(target)
  );
  if (!transaction) {
    return false;
  }
  view.dispatch(transaction.scrollIntoView());
  return true;
}
