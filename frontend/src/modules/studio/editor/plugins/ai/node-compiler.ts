import {
  closeHistory,
  Fragment,
  type EditorState,
} from '@mache-hangar/lunar-editor-core/pm';
import { findSourceParentKey } from '@mache-hangar/lunar-editor-core/source/model';
import { getLunarSourceState } from '@mache-hangar/lunar-editor-core/source/source-map-plugin';
import { findLunarSourceElementRange } from '@mache-hangar/lunar-editor-core/source/source-map';
import { compileSourceStructuralTransaction } from '@mache-hangar/lunar-editor-core/source/structural-compiler';
import { getSourceMutationSteps } from '@mache-hangar/lunar-editor-core/source/source-mutation-step';
import { parseLunarHtml } from '../../runtime/schema';
import type { AiEditProposal } from './protocol';
import {
  nodeContentHtml,
  type AiEditNodeOperation,
  type AiNodeAnchor,
} from './node-operations';
import type { CompileAiEditProposalResult } from './proposal-compiler';
import { clearSourceKeys } from './source-identities';

export function compileNodeOperation(
  state: EditorState,
  proposal: AiEditProposal,
  operation: AiEditNodeOperation,
  sourceOperationId: string
): CompileAiEditProposalResult {
  const source = getLunarSourceState(state)!;
  const reject = (message: string): CompileAiEditProposalResult => ({
    kind: 'rejected',
    code: 'unsupported-operation',
    message,
    proposalId: proposal.proposalId,
    operationId: operation.operationId,
  });
  const resolve = (anchor: AiNodeAnchor) => {
    const node = source.document.nodes.get(anchor.sourceKey);
    const range = findLunarSourceElementRange(
      source.sourceMap,
      anchor.sourceKey
    );
    if (
      node?.kind !== 'element' ||
      node.tagName !== anchor.expectedTagName ||
      findSourceParentKey(source.document, anchor.sourceKey) !==
        anchor.parentSourceKey ||
      !range
    )
      return;
    const pm = state.doc.nodeAt(range.pmFrom);
    if (
      !pm?.isBlock ||
      pm.attrs.sourceKey !== anchor.sourceKey ||
      range.pmTo !== range.pmFrom + pm.nodeSize
    )
      return;
    // Do not bypass the table extension's row/column invariants with generic node commands.
    const position = state.doc.resolve(range.pmFrom);
    for (let depth = position.depth; depth > 0; depth--) {
      const parent = source.document.nodes.get(
        position.node(depth).attrs.sourceKey
      );
      if (parent?.kind === 'element' && parent.tagName === 'table') return;
    }
    return { ...range, pm };
  };
  const target = resolve(operation.target);
  if (!target)
    return reject(
      'The structural target is unavailable or its identity changed.'
    );
  const transaction = closeHistory(state.tr);
  let from = target.pmFrom;
  let to = target.pmTo;
  let before = target.pm.textContent;
  let after = '';
  let destinationPosition: number | undefined;
  try {
    const content = operation.content
      ? clearSourceKeys(parseLunarHtml(nodeContentHtml(operation.content)))
          .content
      : Fragment.empty;
    const insert = operation.action.startsWith('insert_');
    if (insert) {
      from = operation.action === 'insert_before' ? target.pmFrom : target.pmTo;
      to = from;
      before = '';
    }
    if (operation.action.startsWith('move_')) {
      const destination =
        operation.destination && resolve(operation.destination);
      if (!destination) return reject('The move destination is unavailable.');
      destinationPosition =
        operation.action === 'move_before'
          ? destination.pmFrom
          : destination.pmTo;
      if (destinationPosition >= from && destinationPosition <= to)
        return reject('A node cannot move into itself or its descendants.');
      const sourcePos = state.doc.resolve(from);
      if (
        !sourcePos.parent.canReplace(sourcePos.index(), sourcePos.index() + 1)
      )
        return reject('Removing this node violates its parent schema.');
      transaction.delete(from, to);
      const mapped = transaction.mapping.map(destinationPosition);
      const destPos = transaction.doc.resolve(mapped);
      if (
        !destPos.parent.canReplace(
          destPos.index(),
          destPos.index(),
          Fragment.from(target.pm)
        )
      )
        return reject('The destination cannot contain this node.');
      transaction.insert(mapped, target.pm);
    } else {
      const pos = state.doc.resolve(from);
      if (
        !pos.parent.canReplace(
          pos.index(),
          insert ? pos.index() : pos.index() + 1,
          content
        )
      )
        return reject('This structural edit violates the parent schema.');
      transaction.replaceWith(from, to, content);
      after = content.textBetween(0, content.size, '\n');
    }
    if (transaction.doc.eq(state.doc))
      return reject('The structural edit makes no change.');
    const compiled = compileSourceStructuralTransaction(
      transaction,
      source.document,
      source.sourceMap,
      { operationId: sourceOperationId }
    );
    if (compiled.kind !== 'compiled') return reject(compiled.message);
    const step = getSourceMutationSteps(compiled.transaction.steps).at(-1);
    if (!step)
      return reject(
        'The structural compiler did not produce a source mutation.'
      );
    compiled.transaction.setMeta('lunar-ai-edit', {
      requestId: proposal.requestId,
      proposalId: proposal.proposalId,
      sourceOperationId,
    });
    return {
      kind: 'compiled',
      proposal,
      transaction: compiled.transaction,
      sourceMutation: step.forward,
      sourceOperationId,
      changes: [
        {
          operationId: operation.operationId,
          sourceKey: operation.target.sourceKey,
          sourceFrom: 0,
          sourceTo: before.length,
          before,
          after,
          contextBefore: '',
          contextAfter: '',
          pmFrom: from,
          pmTo: to,
          destinationPosition,
        },
      ],
    };
  } catch {
    return reject('The structural edit could not be safely compiled.');
  }
}
