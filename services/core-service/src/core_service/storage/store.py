"""SQLite and filesystem persistence.

Layout under ``data_dir``::

    files/<sha256>      raw file bytes
    lunar-agent.db      sqlite: tables `files`, `review_cases`, `chat_messages`

A database created before the ``lunar-agent.db`` rename is migrated from the
legacy ``redline.db`` file on first open.

A fresh sqlite connection is opened per operation so the store is safe to use
from FastAPI's threadpool without sharing connections across threads.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from fastapi import Request

# Accepted upload extensions → canonical content type.
ALLOWED_TYPES: dict[str, str] = {
    ".pdf": "application/pdf",
    ".html": "text/html",
    ".htm": "text/html",
}

PDF_CONTENT_TYPE = "application/pdf"
HTML_CONTENT_TYPE = "text/html"
UPLOAD_RETENTION = timedelta(hours=24)
DB_FILENAME = "lunar-agent.db"
LEGACY_DB_FILENAME = "redline.db"
_FILE_ID_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_logger = logging.getLogger(__name__)
_SCRIPT_TAG_PATTERN = re.compile(rb"<script\b[^>]*>[\s\S]*?</script\s*>", re.IGNORECASE)
_SCRIPT_START_PATTERN = re.compile(rb"<script\b", re.IGNORECASE)
_STYLE_TAG_PATTERN = re.compile(rb"<style\b[^>]*(?:/>|>[\s\S]*?</style\s*>)", re.IGNORECASE)
_STYLE_START_PATTERN = re.compile(rb"<style\b", re.IGNORECASE)
_REVIEW_NAV_UI_DIV_PATTERN = re.compile(
    rb"<div\b"
    rb"(?=[^>]*\bdata-conversion-critic-review-nav-ui"
    rb"(?:\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]+))?)"
    rb"[^>]*(?:/>|>[\s\S]*?</div\s*>)",
    re.IGNORECASE,
)
_REVIEW_NAV_UI_ATTR_PATTERN = re.compile(
    rb"\bdata-conversion-critic-review-nav-ui\b",
    re.IGNORECASE,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id           TEXT PRIMARY KEY,          -- sha256 hex
    filename     TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size         INTEGER NOT NULL,
    created_at   TEXT NOT NULL,
    pending_upload_at TEXT
);
CREATE TABLE IF NOT EXISTS review_cases (
    id           TEXT PRIMARY KEY,          -- uuid4 hex
    pdf_file_id  TEXT NOT NULL REFERENCES files(id),
    html_file_id TEXT NOT NULL REFERENCES files(id),
    created_at   TEXT NOT NULL,
    update_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_messages (
    sequence       INTEGER PRIMARY KEY AUTOINCREMENT,
    id             TEXT NOT NULL,
    review_case_id TEXT NOT NULL REFERENCES review_cases(id) ON DELETE CASCADE,
    role           TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content        TEXT NOT NULL,
    status         TEXT NOT NULL,
    metadata_json  TEXT NOT NULL DEFAULT '{}',
    created_at     TEXT NOT NULL,
    UNIQUE (review_case_id, id)
);
CREATE INDEX IF NOT EXISTS chat_messages_case_sequence
    ON chat_messages(review_case_id, sequence);
"""


class FileNotFoundInStore(KeyError):
    """Raised when a file id is unknown."""


class ReviewCaseNotFound(KeyError):
    """Raised when a review-case id is unknown."""


class InvalidHtml(ValueError):
    """Raised when uploaded or saved HTML is structurally invalid."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _database_is_empty(db_path: Path) -> bool:
    """Whether every known table in ``db_path`` has zero rows.

    Unknown or unreadable databases are treated as non-empty so a migration can
    never discard data it does not understand.
    """
    try:
        with closing(sqlite3.connect(db_path)) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            for table in ("files", "review_cases", "chat_messages"):
                if table not in tables:
                    continue
                if conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() is not None:
                    return False
        return True
    except sqlite3.Error:
        return False


def _parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _has_pending_upload(row: sqlite3.Row, now: datetime) -> bool:
    if not row["pending_upload_at"]:
        return False
    try:
        return _parse_timestamp(row["pending_upload_at"]) > now - UPLOAD_RETENTION
    except ValueError:
        return True


def _sanitize_html_bytes(data: bytes) -> bytes:
    sanitized = _SCRIPT_TAG_PATTERN.sub(b"", data)
    if _SCRIPT_START_PATTERN.search(sanitized):
        raise InvalidHtml("invalid html: unclosed <script> tag")
    sanitized = _STYLE_TAG_PATTERN.sub(b"", sanitized)
    if _STYLE_START_PATTERN.search(sanitized):
        raise InvalidHtml("invalid html: unclosed <style> tag")
    sanitized = _REVIEW_NAV_UI_DIV_PATTERN.sub(b"", sanitized)
    if _REVIEW_NAV_UI_ATTR_PATTERN.search(sanitized):
        raise InvalidHtml("invalid html: unclosed review navigation <div>")
    return sanitized


class Store:
    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.files_dir = self.data_dir / "files"
        self.db_path = self.data_dir / DB_FILENAME
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self._migrate_legacy_db()
        self._init_db()

    def _migrate_legacy_db(self) -> None:
        """Adopt ``redline.db`` when the renamed database has no data yet.

        The rename must never overwrite a database that already holds rows, so
        a non-empty ``lunar-agent.db`` always wins. An empty one is moved aside
        (kept as ``lunar-agent.db.pre-migration``) before the legacy file is
        promoted.
        """
        legacy_path = self.data_dir / LEGACY_DB_FILENAME
        if not legacy_path.is_file():
            return

        if not self.db_path.is_file():
            legacy_path.replace(self.db_path)
            _logger.warning("Migrated legacy database %s to %s", LEGACY_DB_FILENAME, DB_FILENAME)
            return

        if not _database_is_empty(self.db_path) or _database_is_empty(legacy_path):
            return

        backup_path = self.db_path.with_name(f"{DB_FILENAME}.pre-migration")
        if backup_path.exists():
            return
        self.db_path.replace(backup_path)
        legacy_path.replace(self.db_path)
        _logger.warning(
            "Adopted legacy database %s (empty %s kept as %s)",
            LEGACY_DB_FILENAME,
            DB_FILENAME,
            backup_path.name,
        )

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def _write_connection(self) -> Iterator[sqlite3.Connection]:
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn, conn:
            conn.executescript(_SCHEMA)
            file_columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(files)").fetchall()
            }
            if "pending_upload_at" not in file_columns:
                conn.execute("ALTER TABLE files ADD COLUMN pending_upload_at TEXT")
            columns = {
                row["name"] for row in conn.execute("PRAGMA table_info(review_cases)").fetchall()
            }
            if "update_at" not in columns:
                conn.execute("ALTER TABLE review_cases ADD COLUMN update_at TEXT")
                conn.execute(
                    "UPDATE review_cases SET update_at = created_at WHERE update_at IS NULL"
                )

    # --- files -----------------------------------------------------------

    def save_file(self, filename: str, content_type: str, data: bytes) -> tuple[dict, bool]:
        """Store bytes (content-addressed). Returns (file row, deduplicated)."""
        with self._write_connection() as conn:
            return self._save_file(conn, filename, content_type, data, pending_upload=True)

    def _save_file(
        self,
        conn: sqlite3.Connection,
        filename: str,
        content_type: str,
        data: bytes,
        *,
        pending_upload: bool = False,
    ) -> tuple[dict, bool]:
        if content_type == HTML_CONTENT_TYPE:
            data = _sanitize_html_bytes(data)
        file_id = hashlib.sha256(data).hexdigest()
        now = _now()
        existing = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        if existing is not None:
            if pending_upload:
                conn.execute("UPDATE files SET pending_upload_at = ? WHERE id = ?", (now, file_id))
            # Repair an interrupted earlier write or a missing deduplicated blob.
            if not (self.files_dir / file_id).is_file():
                (self.files_dir / file_id).write_bytes(data)
            return dict(existing), True

        (self.files_dir / file_id).write_bytes(data)
        row = {
            "id": file_id,
            "filename": filename,
            "content_type": content_type,
            "size": len(data),
            "created_at": now,
            "pending_upload_at": now if pending_upload else None,
        }
        conn.execute(
            "INSERT INTO files (id, filename, content_type, size, created_at, pending_upload_at) "
            "VALUES (:id, :filename, :content_type, :size, :created_at, :pending_upload_at)",
            row,
        )
        return row, False

    def get_file(self, file_id: str) -> dict:
        with closing(self._connect()) as conn:
            return self._get_file(conn, file_id)

    @staticmethod
    def _get_file(conn: sqlite3.Connection, file_id: str) -> dict:
        row = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
        if row is None:
            raise FileNotFoundInStore(file_id)
        return dict(row)

    def file_path(self, file_id: str) -> Path:
        """Absolute path to a stored file's bytes (raises if unknown)."""
        self.get_file(file_id)
        return self.files_dir / file_id

    # --- review cases ----------------------------------------------------

    def create_review_case(self, pdf_file_id: str, html_file_id: str) -> dict:
        """Pair an existing PDF file with an existing HTML file.

        Raises FileNotFoundInStore if either id is unknown, ValueError if the
        content types don't match their expected role.
        """
        now = _now()
        row = {
            "id": uuid.uuid4().hex,
            "pdf_file_id": pdf_file_id,
            "html_file_id": html_file_id,
            "created_at": now,
            "update_at": now,
        }
        with self._write_connection() as conn:
            pdf = self._get_file(conn, pdf_file_id)
            html = self._get_file(conn, html_file_id)
            if pdf["content_type"] != PDF_CONTENT_TYPE:
                raise ValueError(f"{pdf_file_id} is not a PDF (got {pdf['content_type']})")
            if html["content_type"] != HTML_CONTENT_TYPE:
                raise ValueError(f"{html_file_id} is not an HTML (got {html['content_type']})")
            conn.execute(
                "INSERT INTO review_cases (id, pdf_file_id, html_file_id, created_at, update_at) "
                "VALUES (:id, :pdf_file_id, :html_file_id, :created_at, :update_at)",
                row,
            )
            conn.execute(
                "UPDATE files SET pending_upload_at = NULL WHERE id IN (?, ?)",
                (pdf_file_id, html_file_id),
            )
        return row

    def get_review_case(self, review_case_id: str) -> dict:
        with closing(self._connect()) as conn:
            return self._get_review_case(conn, review_case_id)

    @staticmethod
    def _get_review_case(conn: sqlite3.Connection, review_case_id: str) -> dict:
        row = conn.execute(
            """
                SELECT
                    rc.id,
                    rc.pdf_file_id,
                    rc.html_file_id,
                    rc.created_at,
                    rc.update_at,
                    pdf.filename AS pdf_filename,
                    html.filename AS html_filename
                FROM review_cases rc
                JOIN files pdf ON pdf.id = rc.pdf_file_id
                JOIN files html ON html.id = rc.html_file_id
                WHERE rc.id = ?
                """,
            (review_case_id,),
        ).fetchone()
        if row is None:
            raise ReviewCaseNotFound(review_case_id)
        return dict(row)

    def update_review_case_html(self, review_case_id: str, html: str) -> dict:
        """Replace a review case's HTML file content and refresh update_at."""
        with self._write_connection() as conn:
            current = self._get_review_case(conn, review_case_id)
            html_row, _deduplicated = self._save_file(
                conn,
                current["html_filename"],
                HTML_CONTENT_TYPE,
                html.encode("utf-8"),
            )
            conn.execute(
                """
                UPDATE review_cases
                SET html_file_id = ?, update_at = ?
                WHERE id = ?
                """,
                (html_row["id"], _now(), review_case_id),
            )
            removed_ids = []
            if current["html_file_id"] != html_row["id"]:
                conn.execute(
                    "UPDATE files SET pending_upload_at = NULL WHERE id = ?", (html_row["id"],)
                )
                removed_ids = self._remove_unreferenced_rows(conn, [current["html_file_id"]])
            updated = self._get_review_case(conn, review_case_id)
        self._remove_file_contents(removed_ids)
        return updated

    def delete_review_case(self, review_case_id: str) -> None:
        """Delete a review case and remove its files if no other case references them."""
        with self._write_connection() as conn:
            current = self._get_review_case(conn, review_case_id)
            conn.execute("DELETE FROM review_cases WHERE id = ?", (review_case_id,))
            removed_ids = self._remove_unreferenced_rows(
                conn,
                [current["pdf_file_id"], current["html_file_id"]],
            )
        self._remove_file_contents(removed_ids)

    @staticmethod
    def _remove_unreferenced_rows(conn: sqlite3.Connection, file_ids: list[str]) -> list[str]:
        removed_ids = []
        now = datetime.now(timezone.utc)
        for file_id in set(file_ids):
            row = conn.execute(
                "SELECT * FROM files WHERE id = ? AND NOT EXISTS "
                "(SELECT 1 FROM review_cases WHERE pdf_file_id = files.id OR html_file_id = files.id)",
                (file_id,),
            ).fetchone()
            if row is not None and not _has_pending_upload(row, now):
                conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
                removed_ids.append(file_id)
        return removed_ids

    def _remove_file_contents(self, file_ids: list[str]) -> list[str]:
        removed_ids = []
        if not file_ids:
            return removed_ids
        # Recheck after the metadata commit; a reupload may have reclaimed the same hash.
        # The write lock prevents uploads or new references racing the physical unlink.
        with self._write_connection() as conn:
            for file_id in file_ids:
                if conn.execute("SELECT 1 FROM files WHERE id = ?", (file_id,)).fetchone():
                    continue
                try:
                    path = self._managed_file_path(file_id)
                    if path.is_file():
                        path.unlink()
                        removed_ids.append(file_id)
                except (OSError, ValueError):
                    # The URL is already revoked. Maintenance can retry the disk-only orphan.
                    _logger.warning(
                        "Could not remove unreferenced content %s", file_id, exc_info=True
                    )
        return removed_ids

    def _managed_file_path(self, file_id: str) -> Path:
        path = self.files_dir / file_id
        if (
            not _FILE_ID_PATTERN.fullmatch(file_id)
            or path.is_symlink()
            or path.resolve().parent != self.files_dir.resolve()
        ):
            raise ValueError("Not a managed content file.")
        return path

    def cleanup_unreferenced_files(
        self,
        *,
        older_than: timedelta = UPLOAD_RETENTION,
        dry_run: bool = True,
    ) -> dict:
        """Preview or reclaim expired metadata and disk-only orphans, never shared files."""
        if older_than < timedelta(0):
            raise ValueError("The retention period cannot be negative.")
        now = datetime.now(timezone.utc)
        cutoff = now - older_than
        candidates: dict[str, dict] = {}
        with self._write_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM files WHERE NOT EXISTS "
                "(SELECT 1 FROM review_cases WHERE pdf_file_id = files.id OR html_file_id = files.id)"
            ).fetchall()
            for row in rows:
                try:
                    self._managed_file_path(row["id"])
                    if _parse_timestamp(row["created_at"]) > cutoff or _has_pending_upload(
                        row, now
                    ):
                        continue
                except (OSError, ValueError):
                    continue
                candidates[row["id"]] = {
                    "file_id": row["id"],
                    "size": row["size"],
                    "source": "metadata",
                }
                if not dry_run:
                    conn.execute("DELETE FROM files WHERE id = ?", (row["id"],))
            for path in self.files_dir.iterdir():
                if path.name in candidates or not _FILE_ID_PATTERN.fullmatch(path.name):
                    continue
                try:
                    managed = self._managed_file_path(path.name)
                    if not managed.is_file():
                        continue
                    stat = managed.stat()
                    if datetime.fromtimestamp(stat.st_mtime, timezone.utc) > cutoff:
                        continue
                except (OSError, ValueError):
                    continue
                if conn.execute("SELECT 1 FROM files WHERE id = ?", (path.name,)).fetchone():
                    continue
                candidates[path.name] = {
                    "file_id": path.name,
                    "size": stat.st_size,
                    "source": "disk-only",
                }
        removed_ids = [] if dry_run else self._remove_file_contents(list(candidates))
        return {
            "dry_run": dry_run,
            "candidate_count": len(candidates),
            "candidate_bytes": sum(item["size"] for item in candidates.values()),
            "removed_contents": len(removed_ids),
            "candidates": list(candidates.values()),
        }

    def list_review_cases(self, page: int = 1, size: int = 10) -> tuple[list[dict], int]:
        """Return review cases newest-first with file names for display."""
        page = max(page, 1)
        size = min(max(size, 1), 100)
        offset = (page - 1) * size
        with closing(self._connect()) as conn:
            total = conn.execute("SELECT COUNT(*) FROM review_cases").fetchone()[0]
            rows = conn.execute(
                """
                SELECT
                    rc.id,
                    rc.pdf_file_id,
                    rc.html_file_id,
                    rc.created_at,
                    rc.update_at,
                    pdf.filename AS pdf_filename,
                    html.filename AS html_filename
                FROM review_cases rc
                JOIN files pdf ON pdf.id = rc.pdf_file_id
                JOIN files html ON html.id = rc.html_file_id
                ORDER BY rc.created_at DESC
                LIMIT ? OFFSET ?
                """,
                (size, offset),
            ).fetchall()
        return [dict(row) for row in rows], int(total)

    def list_chat_messages(
        self, review_case_id: str, limit: int = 100, before: int | None = None
    ) -> tuple[list[dict], bool]:
        self.get_review_case(review_case_id)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM chat_messages WHERE review_case_id = ? "
                "AND (? IS NULL OR sequence < ?) ORDER BY sequence DESC LIMIT ?",
                (review_case_id, before, before, limit + 1),
            ).fetchall()
        return [self._chat_message(row) for row in reversed(rows[:limit])], len(rows) > limit

    def save_chat_message(
        self,
        review_case_id: str,
        message_id: str,
        *,
        role: str,
        content: str,
        status: str,
        metadata_json: dict,
    ) -> dict:
        with closing(self._connect()) as conn, conn:
            if (
                conn.execute(
                    "SELECT 1 FROM review_cases WHERE id = ?", (review_case_id,)
                ).fetchone()
                is None
            ):
                raise ReviewCaseNotFound(review_case_id)
            conn.execute(
                "INSERT INTO chat_messages "
                "(id, review_case_id, role, content, status, metadata_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(review_case_id, id) DO UPDATE SET "
                "content = excluded.content, status = excluded.status, "
                "metadata_json = excluded.metadata_json",
                (
                    message_id,
                    review_case_id,
                    role,
                    content,
                    status,
                    json.dumps(metadata_json, ensure_ascii=False),
                    _now(),
                ),
            )
            row = conn.execute(
                "SELECT * FROM chat_messages WHERE review_case_id = ? AND id = ?",
                (review_case_id, message_id),
            ).fetchone()
        return self._chat_message(row)

    def get_chat_message(self, review_case_id: str, message_id: str) -> dict | None:
        self.get_review_case(review_case_id)
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM chat_messages WHERE review_case_id = ? AND id = ?",
                (review_case_id, message_id),
            ).fetchone()
        return self._chat_message(row) if row is not None else None

    @staticmethod
    def _chat_message(row: sqlite3.Row) -> dict:
        result = dict(row)
        result["metadata_json"] = json.loads(result["metadata_json"])
        return result


def get_store(request: Request) -> Store:
    """The process-wide Store, attached to app.state during app creation."""
    return request.app.state.store
