# Lunar Agentic Core Service

The backend is the FastAPI service for Lunar Agentic review cases. It stores uploaded
PDF/HTML files, pairs them into review cases, serves their content, and persists
reviewed HTML updates.

It does not currently execute the external PDF-to-HTML conversion critic.

## Stack

- Python 3.12+
- FastAPI and uvicorn
- Pydantic and pydantic-settings
- SQLite metadata plus filesystem content storage
- uv for dependency and environment management

## Setup

```bash
cd services/core-service
uv sync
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

- Accepted extensions are `.pdf`, `.html`, and `.htm`.
- Unsupported files are returned in the upload response under `skipped`; they
  do not fail the entire batch.
- File IDs are SHA-256 hashes of stored content, so identical uploads are
  deduplicated.
- Review-case IDs are UUID4 hex strings.
- PDF and HTML slots are validated by content type when a case is created.
- Uploaded and saved HTML has its `<script>`, `<style>`, and critic review-navigation
  UI artifacts removed. Unclosed matching tags are rejected as invalid HTML.

Default storage layout:

```text
services/core-service/data/
|-- files/<sha256>       Stored file bytes
`-- lunar_agentic.db    SQLite files and review_cases metadata
```

`data/` is gitignored. Override the location with `DATA_DIR`.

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
|   `-- review_cases.py          Review-case CRUD endpoints
|-- schemas/                     API request/response models
`-- storage/store.py             SQLite and filesystem persistence
```
