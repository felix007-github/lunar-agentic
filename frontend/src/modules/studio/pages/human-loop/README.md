# Document review page

The page is split by responsibility so page-specific behavior does
not leak into the shared editor or assistant components.

- `page/`: composes the page and owns cross-module state.
- `layout/`: page shell, panel ordering, and resizing.
- `document/`: review-case loading and HTML persistence.
- `editor/`: Rich Text Editor / Raw Editor / Preview views, selected-text context and change-node annotations.
- `assistant/`: page adapter and the compact selected-text context bar.
- `amendments/`: amendment extraction used by validation.
- `validation/`: validation rules, execution state, and editor-node status styles.

Reusable chat, AI transport, retrieval, content rendering, and assistant state live
in `src/modules/studio/components/Assistant`. The page-specific context dock shows a compact,
dismissible copy of the current non-empty editor selection without relying on a
change-marker click.

The toolbar uses the shared `WtTabBar` component as a three-segment view switch.
The product `HtmlEditor` is assembled in `src/modules/studio/editor/components`, using core
source/version/history contracts and shared React hooks/CodeEditor; lunar-agent
review, citation, PDF pages and AI remain App plugins. ProseMirror APIs come from
`@mache-hangar/lunar-editor-core/pm`, not independently installed engine packages.
All views belong to one `HtmlEditor` session: Raw changes commit through its
existing source synchronization when entering Rich or Preview, and Save reads
the current view. Formatting and rich history tools appear only in Rich mode.
Switching views requires accepting or rejecting a pending AI proposal first;
the Assistant receives the current editor mode and only edits in Rich mode.
