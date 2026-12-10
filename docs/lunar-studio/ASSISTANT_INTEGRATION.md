# Lunar Studio Assistant 集成说明

本文保留聊天、编辑提案、上下文与校验协议的集成细节。
日常安装和启动见[应用说明](../../frontend/README.md)，源码按技术职责组织，见[目录说明](../../frontend/src/README.md)。

The document Assistant connects to the Studio module of Lunar API, the shared
Python/FastAPI service on port 8000. In this document, Orchestrator refers to
Studio's orchestration role within that process. It sends versioned
`lunar-ai-edit/v1` requests and validates the matching `requestId` on responses.
The `/human-loop/:id` page hosts the shared Assistant; the former HTML detail
page is no longer a current route.

```env
VITE_API_URL=/api
# Optional endpoint overrides:
# VITE_AI_EDITOR_ENDPOINT=/api/ai-editor/chat
# VITE_AI_RETRIEVAL_ENDPOINT=/api/ai-editor/retrieval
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

`VITE_AI_EDITOR_ENDPOINT` and `VITE_AI_RETRIEVAL_ENDPOINT` are optional overrides.
Their defaults are derived from `VITE_API_URL`, which defaults to `/api`.
The Vite development server proxies `/api` to Lunar API on port 8000. A static
deployment must route `/api` to Lunar API or configure an appropriate API base.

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
  Studio restores at most 6 completed exchanges and 12000 UTF-16 units
  from the documents module through the local ChatStore adapter.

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

From the repository root, `pnpm --dir frontend test:browser studio-ai` runs the
harness with product HTTP transport and test-only
static responses, without a real LLM. Its scenarios cover bounded context/history,
preview, accept/reject, SourceDocument export, Undo/Redo, stale protection and
sibling-list replacement. It opens the current `/human-loop/:id` page with
isolated backend fixtures.

The review page persists conversation history through Studio's local ChatStore
adapter to the documents module. Studio restores bounded completed exchanges for the model; pending,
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
remain structured JSON; see [Assistant](../../frontend/src/components/assistant/README.md).

AI proposals are always validated again inside the editor against the current
SourceDocument version, SourceMap target, and `expectedText` before preview or
application.
