import {
  type Node as ProseMirrorNode,
  Plugin,
  PluginKey,
  type EditorState,
  type Transaction,
  type EditorView,
  Decoration,
  DecorationSet,
} from '@mache-hangar/lunar-editor-core/pm';
import { getLunarCitationAttributes } from '../citation/state';

export type LunarReviewRange = {
  from: number;
  htmlAttrs: Record<string, string>;
  kind: 'block' | 'inline';
  sourceKey?: string;
  tag: 'add' | 'del';
  to: number;
};

type LunarDecorationsState = {
  activeTagPosition: number | null;
  collapsedSections: ReadonlySet<number>;
  decorations: DecorationSet;
};

type LunarDecorationsMeta = {
  revealAt?: number;
  activateTagAt?: number;
  toggleSectionAt?: number;
};

const decorationsKey = new PluginKey<LunarDecorationsState>(
  'lunar-editor-decorations'
);
const targetHighlightKey = new PluginKey<DecorationSet>(
  'lunar-editor-target-highlight'
);
const targetHighlightClass = 'rich-editor__selection-link-target';
export const citationHighlightAttribute = 'data-search-citation-highlight';

const reviewPresence = new WeakMap<ProseMirrorNode, boolean>();
function containsReview(node: ProseMirrorNode): boolean {
  const cached = reviewPresence.get(node);
  if (cached !== undefined) return cached;
  let present = ['review_block', 'review_add', 'review_del'].includes(
    node.type.name
  );
  node.forEach((child) => {
    if (!present) present = containsReview(child);
  });
  reviewPresence.set(node, present);
  return present;
}

function updateInlineDecorations(
  transaction: Transaction,
  decorations: DecorationSet,
  collapsedSections: ReadonlySet<number>,
  activeTagPosition: number | null
) {
  if (containsReview(transaction.before) || containsReview(transaction.doc))
    return undefined;
  const from = transaction.before.content.findDiffStart(
    transaction.doc.content
  );
  const end = transaction.before.content.findDiffEnd(transaction.doc.content);
  if (from === null || !end) return undefined;
  const oldEnd = Math.max(from, end.a);
  const newEnd = Math.max(from, end.b);
  const oldStart = transaction.before.resolve(from);
  const newStart = transaction.doc.resolve(from);
  if (
    !oldStart.sameParent(transaction.before.resolve(oldEnd)) ||
    !newStart.sameParent(transaction.doc.resolve(newEnd)) ||
    !oldStart.parent.sameMarkup(newStart.parent) ||
    !oldStart.depth ||
    !newStart.depth ||
    !(oldStart.parent.isTextblock || oldStart.parent.isInline)
  )
    return undefined;
  let onlyText = true;
  transaction.before.slice(from, oldEnd).content.forEach((node) => {
    if (!node.isText) onlyText = false;
  });
  transaction.doc.slice(from, newEnd).content.forEach((node) => {
    if (!node.isText) onlyText = false;
  });
  if (
    onlyText &&
    oldStart.parent.content.size &&
    newStart.parent.content.size
  ) {
    return decorations.map(transaction.mapping, transaction.doc);
  }
  // Wrapping inline text may add/remove labels inside this container. Rebuild
  // only those, retaining every unrelated DecorationSet branch and widget DOM.
  let oldDepth = oldStart.depth;
  let newDepth = newStart.depth;
  while (oldDepth > 0 && !oldStart.node(oldDepth).isTextblock) oldDepth--;
  while (newDepth > 0 && !newStart.node(newDepth).isTextblock) newDepth--;
  if (!oldDepth || !newDepth) return undefined;
  // SourceUnit canonicalization may replace the entire paragraph even when
  // the visible difference is inside a nested inline element.
  const oldFrom = oldStart.before(oldDepth);
  const oldTo = oldStart.after(oldDepth);
  const removed = decorations
    .find(oldFrom, oldTo)
    .filter((decoration) =>
      decoration.from === decoration.to
        ? decoration.from > oldFrom && decoration.to < oldTo
        : decoration.from >= oldFrom && decoration.to <= oldTo
    );
  const mapped = decorations
    .remove(removed)
    .map(transaction.mapping, transaction.doc);
  const local = buildDecorations(
    transaction.doc,
    collapsedSections,
    activeTagPosition,
    {
      from: newStart.before(newDepth),
      to: newStart.after(newDepth),
    }
  );
  return mapped.add(transaction.doc, local.find());
}

export function getLunarActiveDataTypeTagPosition(
  state: EditorState | undefined
) {
  return state
    ? decorationsKey.getState(state)?.activeTagPosition ?? null
    : null;
}

type TargetHighlightMeta = { clear: true } | { from: number; to: number; citation?: true };

export function getLunarReviewRanges(doc: ProseMirrorNode): LunarReviewRange[] {
  const ranges: LunarReviewRange[] = [];

  doc.descendants((node, position) => {
    if (node.type.name === 'review_block') {
      ranges.push({
        from: position,
        htmlAttrs: node.attrs.htmlAttrs,
        kind: 'block',
        sourceKey:
          typeof node.attrs.sourceKey === 'string'
            ? node.attrs.sourceKey
            : undefined,
        tag: node.attrs.tag,
        to: position + node.nodeSize,
      });
      return false;
    }

    if (node.type.name === 'review_add' || node.type.name === 'review_del') {
      ranges.push({
        from: position,
        htmlAttrs: node.attrs.htmlAttrs || {},
        kind: 'inline',
        sourceKey:
          typeof node.attrs.sourceKey === 'string'
            ? node.attrs.sourceKey
            : undefined,
        tag: node.type.name === 'review_del' ? 'del' : 'add',
        to: position + node.nodeSize,
      });
      return false;
    }

    return true;
  });

  return ranges;
}

const COLLAPSED_SECTION_CLASS = 'collapsed';

function formatSectionTypeLabel(value: string) {
  return value
    .trim()
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .split(' ')
    .map(
      (word) => `${word.charAt(0).toUpperCase()}${word.slice(1).toLowerCase()}`
    )
    .join(' ');
}

export function createSectionTypeLabel(
  label: string,
  position: number,
  expanded = true,
  onToggle?: () => void,
  active = false,
  onActivate?: () => void
) {
  const displayLabel = formatSectionTypeLabel(label);
  const header = document.createElement('span');
  header.className = [
    'collapse-header',
    'html-section-type-label',
    expanded ? '' : COLLAPSED_SECTION_CLASS,
  ]
    .filter(Boolean)
    .join(' ');
  header.contentEditable = 'false';
  header.dataset.htmlEditorArtifact = 'section-type-label';

  const toggleButton = document.createElement('button');
  toggleButton.type = 'button';
  toggleButton.className = 'collapse-toggle';
  toggleButton.dataset.collapsePos = String(position);

  const labelButton = document.createElement('button');
  labelButton.type = 'button';
  labelButton.className = 'data-type-tag';
  labelButton.textContent = displayLabel;

  const controls = [toggleButton, labelButton];
  const setExpandedState = (expanded: boolean) => {
    toggleButton.setAttribute('aria-expanded', String(expanded));
    toggleButton.setAttribute(
      'aria-label',
      `${expanded ? 'Collapse' : 'Expand'} ${displayLabel}`
    );
  };
  const toggleSection = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
    onToggle?.();
  };
  const activateSection = (event: Event) => {
    event.preventDefault();
    event.stopPropagation();
    onActivate?.();
  };

  controls.forEach((button) => {
    button.addEventListener('mousedown', (event) => event.stopPropagation());
  });
  toggleButton.addEventListener('click', toggleSection);
  labelButton.addEventListener('click', activateSection);
  labelButton.setAttribute('aria-label', `Select ${displayLabel} section`);
  labelButton.setAttribute('aria-pressed', String(active));
  setExpandedState(expanded);
  header.append(toggleButton, labelButton);
  return header;
}

export function createDataTypeLabel(
  label: string,
  kind: 'block' | 'inline',
  active = false,
  onActivate?: () => void
) {
  const typeLabel = document.createElement('span');
  typeLabel.className = `data-type-tag data-type-tag--${kind}`;
  typeLabel.contentEditable = 'false';
  typeLabel.dataset.htmlEditorArtifact = `${kind}-type-label`;
  typeLabel.textContent = formatSectionTypeLabel(label);
  typeLabel.setAttribute('role', 'button');
  typeLabel.setAttribute('aria-pressed', String(active));
  typeLabel.addEventListener('mousedown', (event) => event.stopPropagation());
  typeLabel.addEventListener('click', (event) => {
    event.preventDefault();
    event.stopPropagation();
    onActivate?.();
  });
  return typeLabel;
}

function createReviewActions(range: LunarReviewRange) {
  const anchor = document.createElement('span');
  anchor.className = 'lunar-review-actions-anchor';
  anchor.contentEditable = 'false';
  anchor.dataset.htmlEditorArtifact = 'review-actions-anchor';
  anchor.dataset.lunarReviewFrom = String(range.from);
  anchor.dataset.lunarReviewTo = String(range.to);
  anchor.dataset.lunarReviewKind = range.kind;
  anchor.dataset.lunarReviewTag = range.tag;
  anchor.dataset.lunarReviewId = range.htmlAttrs.id || '';

  const actions = document.createElement('span');
  actions.className = 'review-change-actions lunar-review-actions';
  actions.contentEditable = 'false';

  (['accept', 'reject'] as const).forEach((action) => {
    const button = document.createElement('span');
    button.className = 'review-change-actions__button';
    button.contentEditable = 'false';
    button.dataset.reviewAction = action;
    button.textContent = action;
    actions.append(button);
  });

  anchor.append(actions);
  return anchor;
}

function buildDecorations(
  doc: ProseMirrorNode,
  collapsedSections: ReadonlySet<number>,
  activeTagPosition: number | null,
  range?: { from: number; to: number }
) {
  const decorations: Decoration[] = [];

  doc.nodesBetween(
    range?.from ?? 0,
    range?.to ?? doc.content.size,
    (node, offset, parent) => {
      if (range && offset < range.from) return true;
      const sectionType = node.attrs?.htmlAttrs?.['data-type'];
      if (!sectionType || node.content.size === 0) {
        return true;
      }

      const normalizedSectionType = String(sectionType).trim().toLowerCase();
      if (normalizedSectionType === 'citation') {
        decorations.push(
          Decoration.node(
            offset,
            offset + node.nodeSize,
            getLunarCitationAttributes(node.attrs?.htmlAttrs?.['data-anno'])
          )
        );
      }

      const active = activeTagPosition === offset;
      // Position changes when an earlier inline wrapper is added/removed. Keep
      // unchanged labels mounted by keying them to their source node identity.
      const identity = node.attrs.sourceKey || offset;
      if (active) {
        decorations.push(
          Decoration.node(offset, offset + node.nodeSize, {
            class: 'tag-active',
          })
        );
      }

      if (parent === doc) {
        const expanded = !collapsedSections.has(offset);
        decorations.push(
          Decoration.widget(
            offset + 1,
            (view, getPos) =>
              createSectionTypeLabel(
                sectionType,
                offset + 1,
                expanded,
                () => {
                  const widgetPosition = getPos();
                  if (typeof widgetPosition !== 'number') {
                    return;
                  }
                  view.dispatch(
                    view.state.tr.setMeta(decorationsKey, {
                      toggleSectionAt: widgetPosition - 1,
                    } satisfies LunarDecorationsMeta)
                  );
                },
                active,
                () => {
                  const widgetPosition = getPos();
                  if (typeof widgetPosition !== 'number') {
                    return;
                  }
                  view.dispatch(
                    view.state.tr.setMeta(decorationsKey, {
                      activateTagAt: widgetPosition - 1,
                    } satisfies LunarDecorationsMeta)
                  );
                }
              ),
            {
              key: [
                'section-label',
                identity,
                sectionType,
                expanded ? 'expanded' : 'collapsed',
                active ? 'active' : 'inactive',
              ].join('-'),
              side: -10,
              stopEvent: () => true,
              ignoreSelection: true,
            }
          )
        );
        return true;
      }

      // Footnote rows use their reference anchor as the inline affordance. A
      // second block-level "Footnote" chip only adds noise between rows.
      if (normalizedSectionType === 'footnote' && !node.isInline) {
        return true;
      }

      decorations.push(
        Decoration.widget(
          offset + 1,
          (view, getPos) =>
            createDataTypeLabel(
              sectionType,
              node.isInline ? 'inline' : 'block',
              active,
              () => {
                const widgetPosition = getPos();
                if (typeof widgetPosition !== 'number') {
                  return;
                }
                view.dispatch(
                  view.state.tr.setMeta(decorationsKey, {
                    activateTagAt: widgetPosition - 1,
                  } satisfies LunarDecorationsMeta)
                );
              }
            ),
          {
            key: [
              'type-label',
              identity,
              node.isInline ? 'inline' : 'block',
              sectionType,
              active ? 'active' : 'inactive',
            ].join('-'),
            side: -10,
            ignoreSelection: true,
          }
        )
      );
      return true;
    }
  );

  (range ? [] : getLunarReviewRanges(doc)).forEach((range) => {
    const position = range.from + 1;
    decorations.push(
      Decoration.widget(position, () => createReviewActions(range), {
        key: `review-${range.kind}-${range.from}-${range.to}-${range.tag}`,
        side: -5,
      })
    );
  });

  return DecorationSet.create(doc, decorations);
}

function mapCollapsedSections(
  collapsedSections: ReadonlySet<number>,
  transaction: Transaction
) {
  if (!transaction.docChanged) {
    return new Set(collapsedSections);
  }

  const mappedSections = new Set<number>();
  collapsedSections.forEach((position) => {
    const mapped = transaction.mapping.mapResult(position, 1);
    const node = mapped.deleted
      ? undefined
      : transaction.doc.nodeAt(mapped.pos);
    if (node?.attrs?.htmlAttrs?.['data-type']) {
      mappedSections.add(mapped.pos);
    }
  });
  return mappedSections;
}

function mapActiveTagPosition(
  activeTagPosition: number | null,
  transaction: Transaction
) {
  if (!transaction.docChanged || activeTagPosition === null) {
    return activeTagPosition;
  }
  const mapped = transaction.mapping.mapResult(activeTagPosition, 1);
  if (mapped.deleted) {
    return null;
  }
  return transaction.doc.nodeAt(mapped.pos)?.attrs?.htmlAttrs?.['data-type']
    ? mapped.pos
    : null;
}

export function createLunarDecorationsPlugin() {
  return new Plugin<LunarDecorationsState>({
    key: decorationsKey,
    state: {
      init: (_, state) => {
        const collapsedSections = new Set<number>();
        const activeTagPosition = null;
        return {
          activeTagPosition,
          collapsedSections,
          decorations: buildDecorations(
            state.doc,
            collapsedSections,
            activeTagPosition
          ),
        };
      },
      apply: (transaction, pluginState) => {
        const collapsedSections = mapCollapsedSections(
          pluginState.collapsedSections,
          transaction
        );
        let activeTagPosition = mapActiveTagPosition(
          pluginState.activeTagPosition,
          transaction
        );
        const meta = transaction.getMeta(decorationsKey) as
          | LunarDecorationsMeta
          | undefined;
        if (meta?.revealAt !== undefined) {
          const position = meta.revealAt;
          collapsedSections.forEach((from) => {
            const node = transaction.doc.nodeAt(from);
            if (node && from <= position && position < from + node.nodeSize)
              collapsedSections.delete(from);
          });
        }
        if (meta?.toggleSectionAt !== undefined) {
          if (collapsedSections.has(meta.toggleSectionAt)) {
            collapsedSections.delete(meta.toggleSectionAt);
          } else {
            collapsedSections.add(meta.toggleSectionAt);
          }
        }
        if (meta?.activateTagAt !== undefined) {
          activeTagPosition =
            activeTagPosition === meta.activateTagAt
              ? null
              : meta.activateTagAt;
        } else if (transaction.selectionSet) {
          activeTagPosition = null;
        }

        return {
          activeTagPosition,
          collapsedSections,
          decorations:
            meta ||
            (transaction.docChanged &&
              pluginState.activeTagPosition !== activeTagPosition)
              ? buildDecorations(
                  transaction.doc,
                  collapsedSections,
                  activeTagPosition
                )
              : transaction.docChanged
              ? updateInlineDecorations(
                  transaction,
                  pluginState.decorations,
                  collapsedSections,
                  activeTagPosition
                ) ??
                buildDecorations(
                  transaction.doc,
                  collapsedSections,
                  activeTagPosition
                )
              : pluginState.decorations.map(
                  transaction.mapping,
                  transaction.doc
                ),
        };
      },
    },
    props: {
      decorations: (state) =>
        decorationsKey.getState(state)?.decorations ?? null,
    },
  });
}

export function createLunarTargetHighlightPlugin() {
  return new Plugin<DecorationSet>({
    key: targetHighlightKey,
    state: {
      init: () => DecorationSet.empty,
      apply: (transaction, decorations) => {
        const meta = transaction.getMeta(targetHighlightKey) as
          | TargetHighlightMeta
          | undefined;
        if (meta && 'clear' in meta) {
          return DecorationSet.empty;
        }
        if (meta && 'from' in meta) {
          const decoration = meta.citation
            ? Decoration.inline(
                meta.from,
                meta.to,
                { class: targetHighlightClass, [citationHighlightAttribute]: 'true' },
                { citation: true }
              )
            : Decoration.node(meta.from, meta.to, { class: targetHighlightClass });
          return DecorationSet.create(transaction.doc, [decoration]);
        }
        if (!transaction.docChanged) return decorations;
        if (decorations.find().some(decoration => decoration.spec.citation)) return DecorationSet.empty;
        return decorations.map(transaction.mapping, transaction.doc);
      },
    },
    props: {
      decorations: (state) => targetHighlightKey.getState(state),
    },
  });
}

function getTargetNodeRange(view: EditorView, targetElement: HTMLElement) {
  let element: HTMLElement | null = targetElement;
  while (element && element !== view.dom) {
    try {
      const from = view.posAtDOM(element, 0) - 1;
      const node = from >= 0 ? view.state.doc.nodeAt(from) : undefined;
      if (
        node &&
        !node.isText &&
        view.nodeDOM(from) === element &&
        from + node.nodeSize <= view.state.doc.content.size
      ) {
        return { from, to: from + node.nodeSize };
      }
    } catch {
      // Some decoration DOM nodes do not map directly to a document node.
    }
    element = element.parentElement;
  }
  return undefined;
}

export function highlightLunarTarget(
  view: EditorView,
  targetElement: HTMLElement
) {
  const range = getTargetNodeRange(view, targetElement);
  if (!range) {
    return false;
  }
  view.dispatch(view.state.tr.setMeta(targetHighlightKey, range));
  return true;
}

export function highlightLunarCitation(view: EditorView, from: number, to: number) {
  view.dispatch(
    view.state.tr.setMeta(targetHighlightKey, { from, to, citation: true } satisfies TargetHighlightMeta)
  );
}

export function expandLunarSectionsAt(view: EditorView, position: number) {
  view.dispatch(
    view.state.tr.setMeta(decorationsKey, {
      revealAt: position,
    } satisfies LunarDecorationsMeta)
  );
}

export function clearLunarTargetHighlight(view: EditorView) {
  view.dispatch(view.state.tr.setMeta(targetHighlightKey, { clear: true }));
}
