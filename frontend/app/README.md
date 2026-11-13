# Redline Review Application

`app` is the React frontend for managing and reviewing PDF/HTML repair
cases. It consumes the Redline FastAPI service, the `@lpcp/html-editor`
workspace package, and the published `@mache-hangar/components` library.

## Current Routes

| Route | Purpose |
|---|---|
| `/files-center` | List, paginate, upload, create, open, and delete review cases. |
| `/preview/:id` | Review one PDF/HTML pair and save or download the result. |
| `/human-loop/:id` | Review source amendments, edit the consolidated document, and run Skill-guided validation. |

The root route redirects to `/files-center`.

The checked-in development configuration connects the document Assistant to
Orchestrator, the Python/FastAPI service on port 8001. It sends versioned
`lunar-ai-edit/v1` requests and validates the matching `requestId` on responses.
The `/human-loop/:id` page hosts the shared Assistant; the former HTML detail
page is no longer a current route.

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

The shared document Assistant sends bounded context with every request:

- an explicit scope: smart full document (default), current block, surrounding
  content, or document outline;
- the latest SourceDocument generation/revision and exact selected-text anchor;
- optional source content capped by the scope's character budget, with visible
  usage/truncation metadata in the composer;
- bounded conversation context; when history persistence is enabled,
  Orchestrator restores at most 6 completed exchanges and 12000 UTF-16 units
  from Core instead of trusting client-supplied history.

P4 adds intelligent no-selection targeting. A non-empty selection remains the
hard edit target. With only a caret, the editor sends ordered, exact,
budget-bounded SourceText candidates for the whole document; the model chooses
only a request-local candidate ID, and Orchestrator resolves it to trusted
source coordinates. Completed exchanges retain bounded instruction/response
text and accepted/rejected outcomes so follow-ups can use semantic history
without reusing stale coordinates. Ambiguous or truncated targets return a
message instead of an edit.

P5 adds explicit document-wide literal replace-all. Orchestrator returns one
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

The legacy `pnpm test:e2e:ai` harness uses product HTTP transport and test-only
static responses, without a real LLM. Its scenarios cover bounded context/history,
preview, accept/reject, SourceDocument export, Undo/Redo, stale protection and
sibling-list replacement. It still navigates to the removed HTML detail route
and must be migrated to the current page before it is runnable again.

The review page persists conversation history through Orchestrator to Core.
Orchestrator restores bounded completed exchanges for the model; pending,
failed and stopped proposals do not enter model history. Redux caches display
state per document, and accept/reject reports update the stored proposal status.
Without a history adapter, the reusable Assistant keeps only its session cache.
Orchestrator does not maintain a second SourceDocument or reuse stale coordinates.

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

Ordinary assistant text, including streamed and restored replies, is rendered
as Markdown with formula support. The HTTP envelope and editing operations
remain structured JSON; see [Assistant](src/components/Assistant/README.md).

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
- `@mache-hangar/components` for shared UI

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

Start Orchestrator from the repository root before exercising the HTTP AI flow:

```bash
cd services/orchestrator
uv sync --locked
uv run orchestrator
```

Select its Provider explicitly in `services/orchestrator/.env`; use
`AI_PROVIDER=gateway` for the real company model. `AI_PROVIDER=none` is only a
fail-closed state for health/configuration checks and cannot produce proposals.

The Vite server runs at `http://localhost:5000`.

The removed Node service is no longer required. Embedding/Qdrant configuration
and backend checks are documented in [Orchestrator](../../services/orchestrator/README.md).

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
```

`pnpm test:e2e:ai` is a legacy Vite/Chromium harness whose page route needs
migration; do not count its historical result as current verification.

`pnpm test:e2e:sse` still imports the deleted Node service and needs migration;
it is not a runnable Orchestrator browser check in the current checkout.
Orchestrator has separate API, persistence and real TCP disconnect tests under
`services/orchestrator/tests`, run with `uv run --locked pytest -q` there.

Or from the frontend workspace root:

```bash
pnpm build:app
```

## Source Layout

```text
src/
|-- api/task.ts                    Redline API client
|-- components/
|   |-- HtmlEditor/                React wrapper around wt-html-editor
|   |-- Assistant/                 Shared chat, transport, retrieval and Markdown rendering
|   `-- PdfPageStream/             PDF.js page rendering
|-- pages/
|   |-- files-center/              Review-case management
|   |-- preview/                   Linked PDF/HTML review workspace
|   `-- human-loop/                Document, Assistant and validation workspace
|-- router/                        Route definitions
|-- store/                         Redux state
`-- utils/                         API, download, and integration helpers
```
