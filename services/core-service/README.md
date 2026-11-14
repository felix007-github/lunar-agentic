# lunar-agent Core Service

The backend is the FastAPI service for lunar-agent review cases. It stores uploaded
PDF/HTML files, pairs them into review cases, serves their content, and persists
reviewed HTML updates and document chat history.

It does not currently execute the external PDF-to-HTML conversion critic.

Current architecture and runnable verification entry points are linked from the
[project documentation index](../../docs/README.md). Browser lunar-editor-core is a
TypeScript package, distinct from this Core Service: it owns the live edit
projection, while this service persists the HTML only when the page saves it.
Accepting an AI proposal is not itself a file save.

## Stack

- Python 3.12+
- FastAPI and uvicorn
- Pydantic and pydantic-settings
- SQLite metadata plus filesystem content storage
- uv for dependency and environment management

## Setup

For first-time repository setup, run `uv run --locked scripts/setup.py` from the
repository root to install dependencies and Git hooks. To sync only this service:

```bash
cd services/core-service
uv sync --locked
```

Configuration is read from environment variables or an optional `.env` file.
Defaults work for local development; see `.env.example`.

## Run

```bash
uv run core
```

Equivalent module command:

```bash
uv run python -m core_service
```

- API: `http://127.0.0.1:8000`
- Swagger UI: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/health`

The development server runs with reload enabled.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/health` | Return service status and version. |
| `POST` | `/api/files` | Upload PDF/HTML files as multipart form data. |
| `GET` | `/api/files/{file_id}/download` | Return stored file bytes inline. |
| `GET` | `/api/review-cases?page=1&size=10` | List review cases newest first. |
| `POST` | `/api/review-cases` | Pair an uploaded PDF and HTML file. |
| `GET` | `/api/review-cases/{id}` | Get one review case and source filenames. |
| `PUT` | `/api/review-cases/{id}/html` | Replace the review case HTML. |
| `DELETE` | `/api/review-cases/{id}` | Delete a case and unreferenced source files. |
| `GET` | `/api/review-cases/{id}/chat-messages?limit=100&before={sequence}` | Load recent messages or an older page. |
| `GET` | `/api/review-cases/{id}/chat-messages/{message_id}` | Look up one message for a turn transition. |
| `PUT` | `/api/review-cases/{id}/chat-messages/{message_id}` | Save a message or update its status using a stable ID. |

Create-review-case request body:

```json
{
  "pdf_file_id": "<sha256>",
  "html_file_id": "<sha256>"
}
```

Update-HTML request body:

```json
{
  "html": "<!doctype html>..."
}
```

## Storage and Validation

Each review case has one conversation in `chat_messages`. The table is created
automatically at startup for both new and existing databases. It stores a stable
message ID, review-case ID, user/assistant role, content, status, JSON metadata,
creation time and an increasing sequence used for ordering and pagination.
Deleting a review case also deletes its chat messages.

The message PUT body is `{role, content, status, metadata_json}`. Status is one of
`complete`, `error`, `stopped`, `pending`, `accepted`, or `rejected`; metadata is
optional. Repeating a PUT updates content/status/metadata without changing the
original sequence or creation time. GET returns `{items, has_more}`: the latest
100 messages by default (maximum 200), ordered oldest to newest within the page.
Pass the first item's `sequence` as `before` to load the preceding page.

User messages are saved on send and marked pending until a reply is recorded.
Only final assistant messages are saved; SSE fragments and progress events are
transient. Accepted/rejected proposals retain their display status and bounded
conversation summary, not executable operations. Historical pending proposals
must be requested again. Chat persistence is separate from saving edited HTML.
Orchestrator owns the chat lifecycle and calls these storage endpoints. The browser
queries history, starts turns and reports editor outcomes through Orchestrator;
it does not call Core's chat endpoints or save model replies. Orchestrator reads
the stored completed history and applies its own context budget on each request.
Existing chat rows remain compatible; no data migration is needed.

The chat lifecycle service is [Orchestrator](../orchestrator/README.md), a separate
Python/uv application on port 8001. The former Node backend has been removed.
Its `CORE_SERVICE_BASE_URL` defaults to `http://127.0.0.1:8000/api`.
The first lookup of a new user/assistant message returns 404, followed by a
successful PUT to create it. Orchestrator handles that missing-message response
as an expected part of turn creation.

- Accepted extensions are `.pdf`, `.html`, and `.htm`.
- Unsupported files are returned in the upload response under `skipped`; they
  do not fail the entire batch.
- File IDs are SHA-256 hashes of stored content, so identical uploads are
  deduplicated.
- Saving changed HTML releases the previous version immediately when no other
  review case references it. Deleting a case also releases its PDF and current
  HTML. Released file IDs return 404; the database reference change and metadata
  removal commit together before content is removed from disk.
- Newly uploaded or reuploaded content has a 24-hour pending-upload lease until
  it is paired with a case. This protects files that are waiting for case
  creation, including identical content uploaded again while another case is
  being edited. Referenced shared files are always retained.
- Review-case IDs are UUID4 hex strings.
- PDF and HTML slots are validated by content type when a case is created.
- Uploaded and saved HTML has its `<script>`, `<style>`, and critic review-navigation
  UI artifacts removed. Unclosed matching tags are rejected as invalid HTML.

Default storage layout:

```text
services/core-service/data/
`-- files/<sha256>       Stored file bytes
```

The service also maintains a SQLite database directly in `data/`, containing
the `files`, `review_cases`, and `chat_messages` tables. `data/` is gitignored.
Override the location with `DATA_DIR`.

## Reclaim Historical Orphan Files

Older service versions retained previous HTML files after saves. Preview these
unreferenced files with the maintenance command (run from `services/core-service`):

```bash
uv run python -m core_service.cleanup_files
```

The default is **dry-run**: it reports candidate IDs and byte counts without
deleting files. To reclaim the listed files:

```bash
uv run python -m core_service.cleanup_files --apply
```

The default retention period is 24 hours. Override the storage location or use
a longer retention period when needed:

```bash
uv run python -m core_service.cleanup_files --data-dir ./data --older-than-hours 168
```

Cleanup rechecks references under the SQLite write lock. It protects pending
uploads and shared files, and handles both unreferenced database records and
expired SHA-256 content files with no metadata (for example, an interrupted
write or a failed earlier disk removal). It skips unrelated filenames,
directories and symbolic links. It does not run a bulk cleanup automatically
at startup. A disk removal failure is logged and can be retried by this command;
the released file ID is already unavailable for download.

## Verification

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## Source Layout

```text
services/core-service/src/core_service/
|-- app.py                       FastAPI factory and router registration
|-- config.py                    Environment settings
|-- routers/
|   |-- files.py                 Upload and download endpoints
|   |-- review_cases.py          Review-case CRUD endpoints
|   `-- chat_messages.py         Chat history and message storage endpoints
|-- schemas/                     API request/response models
`-- storage/store.py             SQLite and filesystem persistence
```
