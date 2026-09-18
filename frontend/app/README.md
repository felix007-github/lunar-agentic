# Lunar Agentic Review Application

`app-tool` is the React frontend for managing and reviewing PDF/HTML repair
cases. It consumes the Lunar Agentic FastAPI service and the shared
`@lpcp/html-editor` and `@lpcp/components` workspace packages.

## Current Routes

| Route | Purpose |
|---|---|
| `/files-center` | List, paginate, upload, create, open, and delete review cases. |
| `/preview/:id` | Review one PDF/HTML pair and save or download the result. |
| `/html-detail/:id` | Preview and edit one HTML document with the Lunar AI editor client. |
| `/human-loop/:id` | Review source amendments, edit the consolidated document, and run Skill-guided validation. |

The root route redirects to `/files-center`.

The checked-in development configuration connects the HTML detail AI panel to
the Node.js AI Service. It sends the complete `lunar-ai-edit/v1` request and
requires either a `proposal` or `message` response envelope with the same
`requestId`.

```env
VITE_AI_EDITOR_ENDPOINT=http://127.0.0.1:8001/api/ai-editor/chat
VITE_AI_RETRIEVAL_ENDPOINT=http://127.0.0.1:8001/api/ai-editor/retrieval
```

The consolidation page exposes validation as a persistent AI Review chat beside
the source and target documents. Source amendments remain selectable inside the
tool, while the composer can attach a Skill folder and add an optional review
focus without overriding the Skill rules. It derives its read-only validation
endpoint by replacing
the final `/chat` segment with `/validation`. A deployment can override that
with `VITE_AI_VALIDATION_ENDPOINT`. Validation Skill uploads are folder-based:
`skill.yaml` provides metadata, `instructions.md` provides validation guidance,
`rules.json` defines deterministic and AI rules, and optional text references
or examples live below `references/` and `examples/`. Uploaded files are treated
as data and are never executed.

The product frontend has no in-browser Mock transport or regex-based runtime
Provider. Automated tests inject static responses only inside the test process
and still exercise the production transport, proposal preview, editor
validation, and SourceDocument commit path.

`VITE_AI_EDITOR_ENDPOINT` is required in every mode. Development gets it from
the checked-in `.env.development`; deployments must inject their own value.
There is no code-level localhost fallback.

Large-document retrieval coalesces adjacent short source blocks into bounded
semantic windows, uploads the catalog in batches of at most 256 chunks, and
uses an SSE side channel for receiving/indexing/completion progress. The chat
panel displays these operational stages; it does not expose model reasoning.

The HTML detail assistant now sends bounded context with every request:

- an explicit scope: smart full document (default), current block, surrounding
  content, or document outline;
- the latest SourceDocument generation/revision and exact selected-text anchor;
- optional source content capped by the scope's character budget, with visible
  usage/truncation metadata in the composer;
- at most 6 completed conversation exchanges and 12000 history characters.

P4 adds intelligent no-selection targeting. A non-empty selection remains the
hard edit target. With only a caret, the editor sends ordered, exact,
budget-bounded SourceText candidates for the whole document; the model chooses
only a request-local candidate ID, and the AI Service resolves it to trusted
source coordinates. Completed previews add before/after text to conversation
history so follow-ups can refer to the previous sentence without reusing stale
coordinates. Ambiguous or truncated targets return a message instead of an edit.

P5 adds explicit document-wide literal replace-all. The AI Service returns one
proposal containing every trusted match as a normal `replace_text` operation.
With no selection, a direct `replace X with Y` instruction defaults to all exact
document occurrences; an extra `all`/`every` keyword is not required.
The assistant displays the total number of changes and keeps the existing
per-occurrence diff. Accept, reject, stale protection and Undo/Redo apply to the
whole batch atomically.

P2 additionally supports one visible selection that crosses inline formatting
inside the same SourceUnit, such as `Alpha <b>Beta</b>`. The frontend advertises
`replace_selection` only for this `multi_text` context; ordinary single-node
selections continue to advertise `replace_text`. P3 supports continuous sibling
`p`/`h1`–`h6` selections and continuous `li` selections under one `ul/ol`
through `multi_block_text + replace_block_range`; nested-list boundaries,
tables, different parents and model-generated block structure remain rejected.

Run the repeatable Chromium round-trip regression with `pnpm test:e2e:ai`.
The test uses product HTTP transport and test-only static responses; it does not
call a real LLM. It covers bounded context/history, preview, accept/reject,
SourceDocument export, Undo/Redo, stale protection and sibling-list replacement.

Conversation history is owned by the current frontend session and sent with
each request. A proposal enters history only after the user accepts or rejects
it. The AI Service does not maintain a second SourceDocument or rely on stale
server-side editor state.

Proposal response envelope:

```json
{
  "kind": "proposal",
  "protocolVersion": "lunar-ai-edit/v1",
  "offsetUnit": "utf16-code-unit",
  "requestId": "request-103",
  "proposal": {}
}
```

For a normal chat answer, return `kind: "message"` and a non-empty `message`
instead of `proposal`. Structured service error messages are shown to the user;
invalid JSON, protocol mismatches, and responses belonging to another request
are rejected by the transport layer.

AI proposals are always validated again inside the editor against the current
SourceDocument version, SourceMap target, and `expectedText` before preview or
application.

## Review Workspace

The `/preview/:id` page provides:

- Streamed PDF rendering with PDF.js.
- Rich HTML review beside the source PDF.
- Optional PDF-to-HTML page scroll synchronization.
- Page/change selection and heat-bar navigation.
- Previous/next navigation across `<add>` and `<del>` changes.
- Accept/reject review actions and remaining-change counts.
- Rich/Code mode switching through `wt-html-editor`.
- HTML save, reviewed-HTML download, and source-PDF download.

Downloading reviewed HTML is blocked until every `<add>` and `<del>` change has
been accepted or rejected.

## Stack

- React 18 and TypeScript
- Vite 7
- React Router 7
- Redux Toolkit
- Ant Design 5
- PDF.js
- SCSS
- `@lpcp/html-editor` for CodeMirror/ProseMirror HTML editing
- `@lpcp/components` and `@lpcp/icons` for shared UI

## API

In development the application calls `http://127.0.0.1:8000/api`. Start the
backend before using Files Center or the PDF/HTML review route.

The API base URL is currently selected in `src/utils/common.ts` according to
the Vite mode.

## Development

From the frontend workspace root:

```bash
pnpm install
pnpm dev:app
```

Start `services/ai-service` with `pnpm dev` before exercising the HTTP AI flow.
Select its Provider explicitly in `services/ai-service/.env`; use
`AI_PROVIDER=gateway` for the real company model. `AI_PROVIDER=none` is only a
fail-closed state for health/configuration checks and cannot produce proposals.

The Vite server runs at `http://localhost:5000`.

When changing `@lpcp/html-editor`, also keep its Stencil watch process running
in another terminal:

```bash
pnpm dev:html-editor
```

The generated React wrapper imports editor custom elements from
`packages/html-editor/dist`. Running only `pnpm dev:app` can therefore leave
the application on stale editor output.

## Build and Checks

From `frontend/app`:

```bash
pnpm build
pnpm lint
pnpm test
pnpm test:e2e:ai
```

`pnpm test:e2e:ai` starts a temporary Vite server and headless Chromium. It
loads a small HTML document through the normal page APIs and verifies the AI
request, bounded multi-turn history, context metadata, preview, accept,
SourceDocument export, Undo/Redo, reject, and stale proposal protection.

Or from the frontend workspace root:

```bash
pnpm build:app
```

## Source Layout

```text
src/
|-- api/task.ts                    Lunar Agentic API client
|-- components/
|   |-- HtmlEditor/                React wrapper around wt-html-editor
|   `-- PdfPageStream/             PDF.js page rendering
|-- pages/
|   |-- files-center/              Review-case management
|   |-- pdf-html/                  Linked PDF/HTML review workspace
|   `-- html-detail/               HTML and AI editing workspace
|-- router/                        Route definitions
|-- store/                         Redux state
`-- utils/                         API, download, and integration helpers
```
