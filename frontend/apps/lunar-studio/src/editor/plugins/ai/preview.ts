import { nodeContentHtml } from './node-operations';
import {
  closeHistory,
  Plugin,
  PluginKey,
  type EditorState,
  type Transaction,
  type EditorView,
  Decoration,
  DecorationSet,
} from '@mache-hangar/lunar-editor-core/pm';
import {
  compileAiEditProposal,
  type AiCompiledTextChange,
  type CompileAiEditProposalOptions,
  type RejectedAiEditProposal,
} from './proposal-compiler';
import type {
  AiDocumentVersion,
  AiEditProposal,
  AiUpsertSummaryOperation,
} from './protocol';
import { createAiSummaryTemplateHtml } from './summary-template';
import {
  createAiEditNodeReferences,
  type AiEditNodeReference,
} from './navigation';

export type AiTextDiffSegment = {
  type: 'equal' | 'delete' | 'insert';
  text: string;
};

export type AiEditPreviewChange = AiCompiledTextChange & {
  diff: readonly AiTextDiffSegment[];
};

export type AiEditPreview = {
  requestId: string;
  proposalId: string;
  baseVersion: AiDocumentVersion;
  summary: string;
  proposal: AiEditProposal;
  changes: readonly AiEditPreviewChange[];
};

export type AiEditPreviewPluginState = {
  preview?: AiEditPreview;
  stale: boolean;
  decorations: DecorationSet;
};

export type AiEditPreviewSnapshot = {
  preview?: AiEditPreview;
  stale: boolean;
};

export type CreateAiEditPreviewResult =
  | { kind: 'previewed'; preview: AiEditPreview }
  | RejectedAiEditProposal;

export type AiEditPreviewActionResult =
  | {
      kind: 'accepted';
      proposalId: string;
      sourceOperationId: string;
      nodeReferences: AiEditNodeReference[];
    }
  | {
      kind: 'discarded';
      proposalId: string;
    }
  | { kind: 'missing' }
  | RejectedAiEditProposal;

type AiEditPreviewMeta = { clear: true } | { preview: AiEditPreview };

const previewKey = new PluginKey<AiEditPreviewPluginState>(
  'lunar-ai-edit-preview'
);

type MathfieldPreviewElement = HTMLElement & {
  readOnly: boolean;
  smartFence: boolean;
  setValue?: (
    value: string,
    options?: { silenceNotifications?: boolean }
  ) => void;
};

function createTextDiff(before: string, after: string): AiTextDiffSegment[] {
  const beforePoints = Array.from(before);
  const afterPoints = Array.from(after);
  let prefixLength = 0;
  while (
    prefixLength < beforePoints.length &&
    prefixLength < afterPoints.length &&
    beforePoints[prefixLength] === afterPoints[prefixLength]
  ) {
    prefixLength += 1;
  }

  let suffixLength = 0;
  while (
    suffixLength < beforePoints.length - prefixLength &&
    suffixLength < afterPoints.length - prefixLength &&
    beforePoints[beforePoints.length - suffixLength - 1] ===
      afterPoints[afterPoints.length - suffixLength - 1]
  ) {
    suffixLength += 1;
  }

  const segments: AiTextDiffSegment[] = [];
  const prefix = beforePoints.slice(0, prefixLength).join('');
  const removed = beforePoints
    .slice(prefixLength, beforePoints.length - suffixLength)
    .join('');
  const inserted = afterPoints
    .slice(prefixLength, afterPoints.length - suffixLength)
    .join('');
  const suffix = suffixLength
    ? beforePoints.slice(beforePoints.length - suffixLength).join('')
    : '';
  if (prefix) {
    segments.push({ type: 'equal', text: prefix });
  }
  if (removed) {
    segments.push({ type: 'delete', text: removed });
  }
  if (inserted) {
    segments.push({ type: 'insert', text: inserted });
  }
  if (suffix) {
    segments.push({ type: 'equal', text: suffix });
  }
  return segments;
}

function createInsertionWidget(change: AiEditPreviewChange) {
  const element = document.createElement('span');
  element.className = 'lunar-ai-preview__insertion';
  element.contentEditable = 'false';
  element.dataset.htmlEditorArtifact = 'ai-edit-preview';
  element.dataset.aiOperationId = change.operationId;
  element.textContent = change.after;
  return element;
}

function createSummaryPreviewWidget(
  change: AiEditPreviewChange,
  operation: AiUpsertSummaryOperation
) {
  const template = document.createElement('template');
  template.innerHTML = createAiSummaryTemplateHtml(operation.value);
  const element = template.content.firstElementChild as HTMLElement;
  element.contentEditable = 'false';
  element.dataset.htmlEditorArtifact = 'ai-edit-preview';
  element.dataset.aiOperationId = change.operationId;
  element.setAttribute('aria-label', 'Proposed document summary');
  return element;
}

function createMathInsertionWidget(
  change: AiEditPreviewChange,
  display: 'inline' | 'block'
) {
  const element = document.createElement('span');
  element.className = [
    'lunar-ai-preview__insertion',
    'lunar-ai-preview__math-insertion',
    `lunar-ai-preview__math-insertion--${display}`,
  ].join(' ');
  element.contentEditable = 'false';
  element.dataset.htmlEditorArtifact = 'ai-edit-preview';
  element.dataset.aiOperationId = change.operationId;

  if (!change.after) {
    element.textContent = '∅';
    return element;
  }

  const mathfield = document.createElement(
    'math-field'
  ) as MathfieldPreviewElement;
  mathfield.className = 'lunar-ai-preview__math-field';
  mathfield.readOnly = true;
  mathfield.smartFence = true;
  mathfield.tabIndex = -1;
  mathfield.setAttribute('read-only', '');
  mathfield.setAttribute('contenteditable', 'false');
  mathfield.setAttribute('aria-label', `Proposed formula: ${change.after}`);
  mathfield.textContent = change.after;
  mathfield.setValue?.(change.after, { silenceNotifications: true });
  element.appendChild(mathfield);
  return element;
}

function buildPreviewDecorations(state: EditorState, preview: AiEditPreview) {
  const decorations: Decoration[] = [];
  preview.changes.forEach((change) => {
    const operation = preview.proposal.operations.find(
      (candidate) => candidate.operationId === change.operationId
    );
    if (operation?.type === 'edit_node') {
      if (change.pmFrom < change.pmTo) decorations.push(Decoration.node(change.pmFrom, change.pmTo, {
        class: 'lunar-ai-preview__deletion', 'data-ai-operation-id': change.operationId,
        title: `${operation.action}: ${operation.target.expectedTagName}`,
      }));
      if (operation.content || change.destinationPosition !== undefined) {
        decorations.push(Decoration.widget(change.destinationPosition ?? change.pmFrom, () => {
          const element = document.createElement('div');
          element.className = 'lunar-ai-preview__insertion';
          element.setAttribute('data-ai-operation-id', change.operationId);
          element.setAttribute('data-html-editor-artifact', 'true');
          element.contentEditable = 'false';
          if (operation.content) element.innerHTML = nodeContentHtml(operation.content);
          else element.textContent = `Move ${operation.target.expectedTagName} here`;
          return element;
        }, { side: -1, key: `node-edit-${change.operationId}` }));
      }
      return;
    }
    if (
      operation?.type === 'format_selection' ||
      operation?.type === 'wrap_selection'
    ) {
      const addTags =
        operation.type === 'wrap_selection'
          ? [operation.tagName]
          : operation.addTags;
      const removeTags =
        operation.type === 'wrap_selection' ? [] : operation.removeTags;
      const formatTitle = [
        addTags.length ? `Add formatting: ${addTags.join(', ')}` : '',
        removeTags.length ? `Remove formatting: ${removeTags.join(', ')}` : '',
      ]
        .filter(Boolean)
        .join('; ');
      const formatClasses = [
        ...addTags.map((tagName) => `lunar-ai-preview__format--add-${tagName}`),
        ...removeTags.map(
          (tagName) => `lunar-ai-preview__format--remove-${tagName}`
        ),
      ];
      decorations.push(
        Decoration.inline(change.pmFrom, change.pmTo, {
          class: [
            'lunar-ai-preview__format',
            addTags.length ? 'lunar-ai-preview__format--adding' : '',
            removeTags.length ? 'lunar-ai-preview__format--removing' : '',
            ...formatClasses,
          ].join(' '),
          'data-ai-operation-id': change.operationId,
          'data-ai-format-add': addTags.join(','),
          'data-ai-format-remove': removeTags.join(','),
          title: formatTitle,
        })
      );
      return;
    }
    if (operation?.type === 'upsert_summary') {
      if (change.pmFrom < change.pmTo) {
        decorations.push(
          Decoration.node(change.pmFrom, change.pmTo, {
            class: 'lunar-ai-preview__summary-replaced',
            'data-ai-operation-id': change.operationId,
          })
        );
      }
      decorations.push(
        Decoration.widget(
          change.pmFrom,
          () => createSummaryPreviewWidget(change, operation),
          {
            key: `ai-edit-preview-${preview.proposalId}-${change.operationId}`,
            side: -10,
          }
        )
      );
      return;
    }
    const mathDisplay =
      operation?.type === 'set_math_latex'
        ? operation.target.expectedDisplay
        : operation?.type === 'insert_math'
        ? operation.target.display
        : undefined;
    if (change.pmFrom < change.pmTo) {
      const attributes = {
        class: mathDisplay
          ? 'lunar-ai-preview__deletion lunar-ai-preview__math-deletion'
          : 'lunar-ai-preview__deletion',
        'data-ai-operation-id': change.operationId,
      };
      decorations.push(
        mathDisplay
          ? Decoration.node(change.pmFrom, change.pmTo, attributes)
          : Decoration.inline(change.pmFrom, change.pmTo, attributes)
      );
    }
    if (change.after || mathDisplay) {
      decorations.push(
        Decoration.widget(
          change.pmTo,
          () =>
            mathDisplay
              ? createMathInsertionWidget(change, mathDisplay)
              : createInsertionWidget(change),
          {
            key: `ai-edit-preview-${preview.proposalId}-${change.operationId}`,
            side: 10,
          }
        )
      );
    }
  });
  return DecorationSet.create(state.doc, decorations);
}

export function createAiEditPreviewPlugin() {
  return new Plugin<AiEditPreviewPluginState>({
    key: previewKey,
    state: {
      init: () => ({ stale: false, decorations: DecorationSet.empty }),
      apply: (transaction, value, _oldState, newState) => {
        const meta = transaction.getMeta(previewKey) as
          | AiEditPreviewMeta
          | undefined;
        if (meta && 'clear' in meta) {
          return { stale: false, decorations: DecorationSet.empty };
        }
        if (meta && 'preview' in meta) {
          return {
            preview: meta.preview,
            stale: false,
            decorations: buildPreviewDecorations(newState, meta.preview),
          };
        }
        if (value.preview && transaction.docChanged) {
          return {
            preview: value.preview,
            stale: true,
            decorations: DecorationSet.empty,
          };
        }
        return value;
      },
    },
    props: {
      decorations: (state) => previewKey.getState(state)?.decorations,
    },
  });
}

export function createAiEditPreview(
  state: EditorState,
  value: unknown,
  options: CompileAiEditProposalOptions
): CreateAiEditPreviewResult {
  const compiled = compileAiEditProposal(state, value, options);
  if (compiled.kind === 'rejected') {
    return compiled;
  }
  return {
    kind: 'previewed',
    preview: {
      requestId: compiled.proposal.requestId,
      proposalId: compiled.proposal.proposalId,
      baseVersion: compiled.proposal.baseVersion,
      summary: compiled.proposal.summary,
      proposal: compiled.proposal,
      changes: compiled.changes.map((change) => ({
        ...change,
        diff: createTextDiff(change.before, change.after),
      })),
    },
  };
}

export function setAiEditPreview(
  transaction: Transaction,
  preview: AiEditPreview
) {
  return transaction.setMeta(previewKey, {
    preview,
  } satisfies AiEditPreviewMeta);
}

export function clearAiEditPreview(transaction: Transaction) {
  return transaction.setMeta(previewKey, {
    clear: true,
  } satisfies AiEditPreviewMeta);
}

export function getAiEditPreviewState(state: EditorState | undefined) {
  return state ? previewKey.getState(state) : undefined;
}

export function getAiEditPreviewSnapshot(
  state: EditorState | undefined
): AiEditPreviewSnapshot {
  const previewState = getAiEditPreviewState(state);
  return {
    preview: previewState?.preview,
    stale: previewState?.stale || false,
  };
}

export function findAiEditPreviewChangeElement(
  view: EditorView | undefined,
  operationId: string
) {
  if (!view || !operationId) {
    return undefined;
  }
  const previewState = getAiEditPreviewState(view.state);
  if (
    previewState?.stale ||
    !previewState?.preview?.changes.some(
      (change) => change.operationId === operationId
    )
  ) {
    return undefined;
  }
  return Array.from(
    view.dom.querySelectorAll<HTMLElement>('[data-ai-operation-id]')
  ).find((element) => element.dataset.aiOperationId === operationId);
}

export function showAiEditPreview(
  view: EditorView,
  value: unknown,
  options: CompileAiEditProposalOptions
) {
  const result = createAiEditPreview(view.state, value, options);
  if (result.kind === 'previewed') {
    view.dispatch(setAiEditPreview(view.state.tr, result.preview));
  }
  return result;
}

export function acceptAiEditPreview(
  view: EditorView
): AiEditPreviewActionResult {
  const previewState = getAiEditPreviewState(view.state);
  const preview = previewState?.preview;
  if (!preview) {
    return { kind: 'missing' };
  }
  const result = compileAiEditProposal(view.state, preview.proposal, {
    requestId: preview.requestId,
  });
  if (result.kind === 'rejected') {
    return result;
  }
  clearAiEditPreview(result.transaction);
  const nodeReferences = createAiEditNodeReferences(
    result.transaction,
    result.changes
  );
  view.dispatch(result.transaction);
  view.dispatch(closeHistory(view.state.tr));
  return {
    kind: 'accepted',
    proposalId: preview.proposalId,
    sourceOperationId: result.sourceOperationId,
    nodeReferences,
  };
}

export function discardAiEditPreview(
  view: EditorView
): AiEditPreviewActionResult {
  const preview = getAiEditPreviewState(view.state)?.preview;
  if (!preview) {
    return { kind: 'missing' };
  }
  view.dispatch(clearAiEditPreview(view.state.tr));
  return { kind: 'discarded', proposalId: preview.proposalId };
}
