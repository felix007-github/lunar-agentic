# Assistant

Reusable AI editing module for the App product `HtmlEditor`. It combines the assistant
panel shell, chat UI, context collection, retrieval, long-document summaries,
proposal preview, progress reporting, and accept/reject handling.

The product editor and AI protocol live in `src/editor`; this module does not
import a generic editor package for lunar-agent behavior. `HtmlEditorElement` is the
local alias for the typed React `HtmlEditorApi` ref, not a Custom Element.
The base lunar-editor-core and lunar-editor-react packages do not contain this chat flow.

```tsx
import { useRef } from "react";
import HtmlEditor, { type HtmlEditorElement } from "@/components/HtmlEditor";
import { Assistant, useAssistantState } from "@/components/Assistant";

const editorRef = useRef<HtmlEditorElement | null>(null);

const assistant = useAssistantState();

<HtmlEditor
  ref={editorRef}
  content={html}
  onAiEditPreviewChange={assistant.onPreviewChange}
/>
<Assistant
  editorRef={editorRef}
  editorMode={editorMode}
  documentId={documentId}
  preview={assistant.preview}
  onPreviewChange={assistant.onPreviewChange}
  onAccepted={handleAccepted}
/>
```

Pages remain responsible for layout, resizing, persistence, and deciding whether a
pending proposal blocks save. Custom AI and retrieval transports can be supplied
through the component props or created from the exports in `./ai`.

## Chat module layout

`chat/Assistant.tsx` assembles the panel and keeps the keyed document boundary.
Its public `AssistantProps` / `AssistantTool` exports remain compatible with existing imports.

| Module | Responsibility |
| --- | --- |
| `chat/useAssistantSession.ts` | Turn/request lifecycle, streaming state, cancellation and editor selection cleanup |
| `chat/useProposalPreview.ts` | Pending proposal tracking, accept/reject outcomes and navigation actions |
| `chat/AssistantMessages.tsx` | Saved messages, history pagination, streaming reply and automatic scrolling |
| `chat/AssistantComposer.tsx` | Input, tools popover, context budget and send/stop controls |
| `chat/RequestProgress.tsx`, `chat/ProposalPreview.tsx` | Request progress and pending changes |
| `chat/workflows/resolve-context.ts` | Scope routing, complete document context and retrieval |
| `chat/workflows/summarize-document.ts` | Bounded summary planning, concurrent map and ordered reduce |
| `chat/workflows/resolve-literal.ts` | Exact replacement/formatting context and one bounded retry |
| `chat/workflows/run-assistant-request.ts` | Composes those workflows and validates the preview |

Workflows receive typed editor/transport callbacks and own no React state. The session
hook owns request identity, aborts on document changes, and prevents late responses from
updating another session. Presentation components keep the existing DOM classes and test IDs.
`test/assistant-workflow.test.mjs` covers routing, literal retry identity, out-of-order
summary chunks and cancellation; browser regression exercises the assembled UI.

## Document chat history

The review page passes `historyStore={reviewCaseChatHistory}` to persist one
conversation per review-case `documentId` through the Orchestrator. The reusable
component's `historyStore` prop is optional; without it, messages remain in the
Redux cache for that document until a page reload. Changing `documentId` resets the UI, aborts the active
request and loads that document's history. The retrieval/conversation session ID
is still fresh on each mount, so an old retrieval index cannot be reused against
a newly loaded editor version.

The component must render under the application's Redux `Provider`, with the
`chat` reducer registered (already configured in `src/store/index.ts`). HTTP
history/turn responses and SSE events dispatch actions before the page reads
them through typed selectors:

`Orchestrator HTTP/SSE → thunks/actions → chat.documents[documentId] → selectors → Assistant`

`chatSlice.ts` owns messages, history pagination/loading/errors, outcome sync
retries, and transient reply text/progress/timing. `chatThunks.ts` handles history
and outcome API calls. Session and request IDs prevent late results from updating
a different or remounted chat. Failed outcome sync remains retryable after
navigating away and back; retrying only reports the outcome and never reapplies
an editor change. Reloading the browser fetches persisted history from Orchestrator;
Redux is the UI cache, not a replacement for server persistence. Partial streamed
text is cleared on completion, cancellation and unmount. Editor instances,
AbortControllers and HTTP clients stay outside Redux so state/actions remain
serializable. Input text and popover state remain local UI state.

`chat-history.ts` derives all chat URLs from `VITE_AI_EDITOR_ENDPOINT`. Before
collecting context, the UI starts a turn with the user's instruction. Every
scope/edit/map/reduce request carries the same `X-Chat-Turn-Id` header. Orchestrator
loads bounded history from Core Service, saves the final result and only then
sends the terminal SSE event. The browser never submits assistant content or
assembles restored model history. Internal stage results and streaming fragments
are not chat messages.

The UI blocks new requests until history loads, supports older-message paging,
and reports accepted/rejected/stopped/failed editor outcomes to Orchestrator.
Failed outcome reports can be retried without repeating the editor operation.
An active server request records a stopped status on disconnect; interruption
between stages can leave the user message labeled unfinished. The Orchestrator's
`CORE_SERVICE_BASE_URL` points to Core's `/api` (local default port 8000).

Only completed ordinary replies and accepted/rejected proposal summaries enter
the bounded model history. Historical messages never call editor preview or
accept APIs, and pending historical proposals have no executable buttons. An
accepted status means accepted into the editor; saving the document remains a
separate action. Chat history created before this feature cannot be recovered.

The former `pnpm test:e2e:sse` harness covers persistence, reload, retries,
proposal states, pagination and document isolation, but still imports the
deleted Node backend. It requires migration before it can run again; it is not
current browser verification for Orchestrator. Backend API/persistence/real TCP
disconnect checks live in `services/orchestrator/tests`. Core Service tests
verify SQLite persistence, startup compatibility, pagination, validation and
delete cascading.

## Streaming chat

Assistant replies use `content/MarkdownMessage.tsx` for streaming, completed and
restored history. `react-markdown` and `remark-gfm` render headings, emphasis,
lists, quotations, code and tables. Only the streaming display copy passes through
`remend` to complete unfinished Markdown; Redux, HTTP and stored messages keep the
original text. Completed history is rendered literally without guessed closings.
Old messages are memoized, while active Markdown rendering uses a deferred value.
The input/composer appearance is unchanged; user messages retain their existing display.

The math adapter uses Markdown source positions to protect code, HTML and link
destinations before preserving the existing `\(...\)`, `\[...\]`, `$...$`
and `$$...$$` formulas for MathLive. Currency remains text. Formulas are rendered
when their delimiters close; code examples stay literal. Raw HTML is escaped,
links are limited to HTTP(S)/mailto, and image syntax displays alt text without
automatically requesting model-generated URLs. SCSS is scoped to `.ai-markdown`.

`src/utils/sse.ts` provides the shared fetch-based `requestSse` and
`readServerSentEvents` utilities. It handles SSE negotiation, UTF-8/chunk framing,
comments, multiline data, cancellation and reader cleanup, with no AI, editor
or Redux dependencies. It accepts ordinary `RequestInit` options (including POST
bodies and custom headers), returns the HTTP response plus an event iterator,
and leaves HTTP errors or JSON fallback bodies unread for the caller. Consume
the iterator with `for await`; breaking it cancels and releases the stream.
There is no automatic retry or reconnect. The chat transport interprets
`progress`/`message-delta`/`result`/`error`, validates request IDs and proposals,
and converts errors to chat-specific messages. The existing Axios-based
`utils/serve.ts` continues to handle its ordinary JSON APIs.

The default transport posts the existing `lunar-ai-edit/v1` request to
`VITE_AI_EDITOR_ENDPOINT` with `Accept: text/event-stream`. No endpoint or API
key change is required. Older services that return JSON remain compatible.
Clients that omit the SSE Accept header still receive the original JSON reply.

SSE event names are `progress`, `message-delta`, `result`, and `error`. Every
payload includes the request ID. `result` contains the full existing transport
response and is terminal; EOF without a result is an error, not a successful
partial response. Requests are never automatically replayed after disconnection.

Ordinary model replies stream into a temporary message bubble. Structured edit
operations, source coordinates, scope decisions and summary chunks are not
displayed as raw token deltas. The final response replaces the temporary bubble;
only a fully validated proposal can enter the existing editor preview/accept
flow. Temporary text is discarded on failure or cancellation and is never added
to conversation history. During generation the send button becomes a stop
button; aborting closes the stream and cancels upstream model work.

Before the first reply fragment, the same bubble shows a compact waiting label.
The detailed progress card appears only after routing to a document workflow
(or immediately for the dedicated summary action). It is hidden when reply text
starts streaming, so progress events do not compete with the answer bubble.
Completed, failed and stopped requests remove both transient displays before
waiting for editor selection cleanup.

The first `scope-resolution` call doubles as a chat-or-document router. It can
return a final `message` for a self-contained non-editing request (even with an
existing editor selection). The UI streams that answer while Orchestrator saves
the completed exchange: no second model call or document retrieval is
made. Editing or document-dependent requests still return the existing
`scope-resolution` result and proceed through the original context/preview flow.
The decision is made by the model, not by a keyword/regex classifier. This step
accepts only a strict direct-message or scope-decision JSON shape, never editing
operations, and does not display unstructured routing output.

The service uses Chat Completions `stream: true` for the initial router and main
editing/chat call, projecting only message text from the model's JSON envelope. The configured
compatible gateway must support streaming and a final `finish_reason: "stop"`.
Summary helper calls can still complete as a whole while SSE heartbeats
keep the browser connection alive. A reverse proxy must allow long-lived
responses and disable response buffering (the service sends
`X-Accel-Buffering: no` and `Cache-Control: no-cache, no-transform`). Heartbeats
are sent every 15 seconds. Partial output is never executed as an edit.

### Accepted edits → editor nodes

`acceptAiEditPreview()` returns read-only `nodeReferences` for the resulting
paragraphs/leaf blocks (deduplicated, at most 100). The accept outcome carries
these through Orchestrator to Core's existing `metadata_json`; no database
migration is required. Redux restores them with the display messages, including
after a failed-save retry. They are never added to model conversation history
or used to replay an edit.

`MessageNodeLinks` calls the editor's `revealAiEditNode()` method. It validates
content fingerprints and neighboring nodes, resolves duplicates conservatively,
expands the containing section, scrolls and briefly highlights through editor
decorations. It does not restore a native text selection or write markers into
the source HTML. Changed/deleted or ambiguous destinations show a local notice.
Legacy messages without references keep their existing display.

Browser checks (from `frontend/apps/lunar-studio`):

- `node scripts/ai-chat-node-navigation-e2e.mjs` uses the real editor component
  to verify reparse, scrolling, expansion and highlight cleanup.
- `node scripts/ai-chat-sse-e2e.mjs` runs the real Python Orchestrator HTTP/CORS/SSE
  stack with an in-memory Core store and controlled model provider.
- `pnpm test:browser` runs editing, SSE and node-navigation checks together.
