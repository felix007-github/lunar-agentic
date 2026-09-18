# HTML Editor

`@lpcp/html-editor` is the reusable HTML-review editor package used by Lunar Agentic.
It is built with Stencil and publishes web components plus generated React and
Vue wrappers.

The canonical AI-edit capability matrix is documented in
[`docs/LUNAR_AI_EDITOR_CAPABILITIES.md`](../../../docs/LUNAR_AI_EDITOR_CAPABILITIES.md).

## Components

### `wt-code-editor`

A CodeMirror 6 source editor for HTML, XML, and JSON. It supports formatting,
diff display, change tracking, selection-aware reveal targets, and programmatic
layout/value methods.

### `wt-lunar-editor`

A ProseMirror-based visual review editor. It renders tracked `<add>` and `<del>`
changes, provides accept/reject controls, page markers, change navigation,
selection actions, undo/redo, and target reveal by element ID/path/text.

In Rich mode, typing `$$` in an otherwise empty paragraph creates an editable
display-formula field powered entirely by the locally bundled MathLive runtime.
Typing `$.$` inside a paragraph creates an editable inline-formula field; the
dot is only a trigger placeholder and is not stored. Formula source is preserved
as LaTeX in a `data-latex` attribute.

Lunar uses a permissive HTML schema with custom-node fallbacks for tags that do
not need dedicated editing behavior. Direct inline content inside structural
containers such as `li`, `td`, and `th` is wrapped internally when ProseMirror
requires a text block and unwrapped during serialization.

### `wt-html-editor`

The host component that coordinates Lunar Rich mode and CodeMirror Code mode.
It manages mode switching, formatting, selection/reveal targets, scroll
restoration, page navigation, and the current HTML session.

## HTML Preservation Strategy

Rich-mode export serializes the authoritative immutable `SourceDocument`
directly. It never falls back to serializing the full ProseMirror document or
applying review/dirty-block string patches:

- Accept/reject operations carry explicit source-node `remove`/`unwrap` targets
  and review-operation metadata in reversible ProseMirror Steps. One stable
  operation ID keeps the source document and exact Undo/Redo history event
  aligned.
- Ordinary text and stable-parent structural edits compile to source mutations
  in the same ProseMirror transaction.
- Untouched source slices retain comments, unknown tags, whitespace, attribute
  formatting, and character entities byte-for-byte.
- If a Rich transaction cannot be represented in source state, `getHtml()`
  throws a `LunarSourceExportError`; stale HTML is never returned silently.
- `sourceStateChange` reports synchronized/untracked/conflict transitions and
  `sourceExportError` reports failed export attempts to host applications.
- Undo automatically clears an untracked state when the ProseMirror document
  again equals the source projection. `restoreLastSynchronizedSource()` offers
  an explicit, user-confirmed recovery path when Undo is not appropriate.
- `wt-html-editor` owns one full-document `SourceDocument` session. Before a
  Rich-to-Code reveal, Code mode formats a clean display baseline and then
  resolves the target against that formatted projection. Formatting alone does
  not advance the source revision. The Code toolbar keeps an explicit `Format`
  command for reformatting later Code edits; an actual Code edit is parsed into
  the next source revision before Rich is rebuilt.
- Rich display HTML and Rich export HTML have separate baselines, so generated
  page markers do not turn `getHtml()` or a zero-edit mode switch into a source
  change.
- A committed Code edit creates a reversible source checkpoint and explicitly
  resets CodeMirror history before Rich is rebuilt. Rich and Code local
  Undo/Redo run first; an otherwise unhandled `Ctrl/Cmd+Z`, `Ctrl/Cmd+Y`, or
  `Ctrl/Cmd+Shift+Z` crosses the checkpoint. New Rich or Code branches clear
  checkpoint Redo.

The source-aware mutation engine lives under `wt-lunar-editor/core/source`. Its
lossless tree preserves original source
ranges, comments, unknown tags, attribute formatting, and untouched character
entities. Exact text edits and stable-parent structural edits are compiled into
reversible mutation Steps and stay synchronized through ProseMirror Undo/Redo.
Structural reconciliation covers split, merge, cross-block delete, and block or
inline paste while retaining siblings outside the affected source range.
Accept/Reject now removes or unwraps exact source nodes and participates in the
same history event as the Rich document change. The legacy dirty-block and
review patch plugin has been removed; review intent now lives in a focused
`ReviewOperationStep` under `core/review`.

Source synchronization and the current lossless HTML can be inspected with:

```js
await document.querySelector('wt-html-editor')?.getSourceState()
```

Cross-editor source history can be inspected or controlled explicitly:

```js
const editor = document.querySelector('wt-html-editor')
await editor?.getSourceHistoryState()
await editor?.undoSourceCheckpoint()
await editor?.redoSourceCheckpoint()
```

`sourceCheckpointChange` reports checkpoint creation, Undo, and Redo with the
current source-history depth.

Programmatic mode switching returns whether the requested mode became active:

```js
const didEnterCode = await document.querySelector('wt-html-editor')
  ?.setEditorMode('raw')
```

## Installation

```bash
pnpm add @lpcp/html-editor
```

Load the generated global styles once:

```ts
import '@lpcp/html-editor/dist/lpcp-html-editor.css';
```

React usage:

```tsx
import { WtHtmlEditor } from '@lpcp/html-editor/react';

export function ReviewEditor({ html }: { html: string }) {
  return <WtHtmlEditor content={html} />;
}
```

## Package Exports

- `@lpcp/html-editor` - Stencil component types and custom-element package.
- `@lpcp/html-editor/core` - shared HTML/session/review utilities and types.
- `@lpcp/html-editor/react` - generated React wrappers.
- `@lpcp/html-editor/vue` - generated Vue wrappers.
- `@lpcp/html-editor/loader` - Stencil loader.
- `@lpcp/html-editor/dist/components` - custom-element entry points.

## Development

From the frontend workspace root:

```bash
pnpm dev:html-editor
```

Or from this package:

```bash
pnpm dev
```

Stencil watches source changes and updates `dist`, the generated wrappers, and
the local test site. Keep this process running while testing editor changes in
`app-tool`; the React wrapper imports custom elements from `dist/components`.

## Build and Verification

```bash
pnpm build
pnpm typecheck
pnpm test
```

The build runs Stencil first, then compiles the generated React and Vue wrapper
outputs.

## Source Layout

```text
src/
|-- components/
|   |-- wt-code-editor/
|   |-- wt-html-editor/
|   `-- wt-lunar-editor/
|       `-- core/
|           |-- patch/
|           |-- review/
|           |-- schema/
|           |-- selection/
|           |-- source/
|           `-- decorations/
|-- styles/
`-- utils/
```

Component-level `readme.md` files are generated by Stencil from decorators and
must not be treated as hand-maintained architecture documentation.
