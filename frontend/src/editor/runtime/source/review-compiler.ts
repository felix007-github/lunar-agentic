import {
  type Node as ProseMirrorNode,
  type Transaction,
  Transform,
} from '@mache-hangar/lunar-editor-core/pm';
import { projectLunarSourceDocument } from '../schema/index';
import {
  findSourceParentKey,
  getSourceNode,
  type SourceDocument,
} from '@mache-hangar/lunar-editor-core/source/model';
import {
  applySourceMutationBatch,
  applySourceMutationBatchWithCleanup,
  createRemoveNodeMutation,
  createSourceMutationBatch,
  createUnwrapNodeMutation,
  SourceMutationError,
  type SourceMutation,
} from '@mache-hangar/lunar-editor-core/source/mutation';
import type { LunarSourceMap } from '@mache-hangar/lunar-editor-core/source/source-map';
import { SourceMutationStep } from '@mache-hangar/lunar-editor-core/source/source-mutation-step';
import { projectReviewTransaction } from './review-projection';

export type LunarReviewSourceTarget = {
  mode: 'remove' | 'unwrap';
  sourceKey: string;
};

export type ReviewTransactionCompileFailure = {
  code:
    | 'review-source-target-invalid'
    | 'review-source-target-missing'
    | 'review-source-projection-mismatch';
  message: string;
};

export type ReviewTransactionCompileResult =
  | { kind: 'compiled'; transaction: Transaction; operationId: string }
  | ({
      kind: 'unsupported';
      transaction: Transaction;
    } & ReviewTransactionCompileFailure);

function failure(
  transaction: Transaction,
  code: ReviewTransactionCompileFailure['code'],
  message: string
): ReviewTransactionCompileResult {
  return { kind: 'unsupported', transaction, code, message };
}

function findProjectedNode(doc: ProseMirrorNode, sourceKey: string) {
  let result: { node: ProseMirrorNode; position: number } | undefined;
  doc.descendants((node, position) => {
    if (node.attrs?.sourceKey === sourceKey) {
      result = { node, position };
      return false;
    }
    return result ? false : undefined;
  });
  return result;
}

function reconcileReviewParents(
  doc: ProseMirrorNode,
  projectedDoc: ProseMirrorNode,
  parentKeys: ReadonlySet<string>
) {
  const transform = new Transform(doc);
  for (const parentKey of parentKeys) {
    const current = findProjectedNode(transform.doc, parentKey);
    const projected = findProjectedNode(projectedDoc, parentKey);
    if (!current || !projected || current.node.eq(projected.node)) {
      continue;
    }
    transform.replaceWith(
      current.position,
      current.position + current.node.nodeSize,
      projected.node
    );
  }
  return transform;
}

export function compileSourceReviewTransaction(
  transaction: Transaction,
  sourceDocument: SourceDocument,
  sourceMap: LunarSourceMap,
  operationId: string,
  targets: readonly LunarReviewSourceTarget[]
): ReviewTransactionCompileResult {
  if (!targets.length) {
    return failure(
      transaction,
      'review-source-target-missing',
      'The review transaction does not identify any source nodes.'
    );
  }

  const seen = new Set<string>();
  const parentKeys = new Set<string>();
  const mutations: SourceMutation[] = [];
  let stagedDocument = sourceDocument;

  try {
    for (const target of targets) {
      if (seen.has(target.sourceKey)) {
        return failure(
          transaction,
          'review-source-target-invalid',
          `Review source node ${target.sourceKey} is targeted more than once.`
        );
      }
      seen.add(target.sourceKey);

      const parentKey = findSourceParentKey(stagedDocument, target.sourceKey);
      if (parentKey && parentKey !== sourceDocument.rootKey) {
        parentKeys.add(parentKey);
      }

      const sourceNode = getSourceNode(stagedDocument, target.sourceKey);
      if (
        sourceNode.kind !== 'element' ||
        (sourceNode.tagName !== 'add' && sourceNode.tagName !== 'del')
      ) {
        return failure(
          transaction,
          'review-source-target-invalid',
          `Source node ${target.sourceKey} is not an add or del element.`
        );
      }

      const mutation =
        target.mode === 'unwrap'
          ? createUnwrapNodeMutation(stagedDocument, target.sourceKey)
          : createRemoveNodeMutation(stagedDocument, target.sourceKey);
      mutations.push(mutation);
      stagedDocument = applySourceMutationBatch(
        stagedDocument,
        createSourceMutationBatch([mutation], operationId)
      ).document;
    }
  } catch (error) {
    const message =
      error instanceof SourceMutationError || error instanceof Error
        ? error.message
        : 'The review source target could not be resolved.';
    return failure(transaction, 'review-source-target-invalid', message);
  }

  const applied = applySourceMutationBatchWithCleanup(
    sourceDocument,
    createSourceMutationBatch(mutations, operationId)
  );
  const { forward } = applied;
  const local = projectReviewTransaction(
    transaction,
    sourceDocument,
    applied.document,
    sourceMap,
    targets
  );
  if (local) {
    local.reconciliation.steps.forEach((step) => transaction.step(step));
    transaction.step(
      new SourceMutationStep(
        forward,
        applied.inverse,
        local.sourceMap,
        sourceMap
      )
    );
    return { kind: 'compiled', transaction, operationId };
  }
  const projection = projectLunarSourceDocument(
    applied.document,
    transaction.doc.type.schema
  );
  const reconciliation = projection.doc.eq(transaction.doc)
    ? new Transform(transaction.doc)
    : reconcileReviewParents(transaction.doc, projection.doc, parentKeys);
  if (!projection.doc.eq(reconciliation.doc)) {
    return failure(
      transaction,
      'review-source-projection-mismatch',
      'The source review mutation does not match the ProseMirror review result.'
    );
  }

  reconciliation.steps.forEach((step) => transaction.step(step));
  transaction.step(
    new SourceMutationStep(
      forward,
      applied.inverse,
      projection.sourceMap,
      sourceMap
    )
  );
  return {
    kind: 'compiled',
    transaction,
    operationId,
  };
}
