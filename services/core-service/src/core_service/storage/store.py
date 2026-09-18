"""SQLite and filesystem persistence.

Layout under ``data_dir``::

    files/<sha256>        raw file bytes
    lunar_agentic.db      sqlite: tables `files`, `review_cases`

A fresh sqlite connection is opened per operation so the store is safe to use
from FastAPI's threadpool without sharing connections across threads.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import uuid
from datetime import datetime, timezone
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
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_cases (
    id           TEXT PRIMARY KEY,          -- uuid4 hex
    pdf_file_id  TEXT NOT NULL REFERENCES files(id),
    html_file_id TEXT NOT NULL REFERENCES files(id),
    created_at   TEXT NOT NULL,
    update_at    TEXT NOT NULL
);
"""


class FileNotFoundInStore(KeyError):
    """Raised when a file id is unknown."""


class ReviewCaseNotFound(KeyError):
    """Raised when a review-case id is unknown."""


class InvalidHtml(ValueError):
    """Raised when uploaded or saved HTML is structurally invalid."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
        self.db_path = self.data_dir / "lunar_agentic.db"
        self.files_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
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
        if content_type == HTML_CONTENT_TYPE:
            data = _sanitize_html_bytes(data)
        file_id = hashlib.sha256(data).hexdigest()
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
            if existing is not None:
                return dict(existing), True

            (self.files_dir / file_id).write_bytes(data)
            row = {
                "id": file_id,
                "filename": filename,
                "content_type": content_type,
                "size": len(data),
                "created_at": _now(),
            }
            conn.execute(
                "INSERT INTO files (id, filename, content_type, size, created_at) "
                "VALUES (:id, :filename, :content_type, :size, :created_at)",
                row,
            )
        return row, False

    def get_file(self, file_id: str) -> dict:
        with self._connect() as conn:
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
        pdf = self.get_file(pdf_file_id)
        html = self.get_file(html_file_id)
        if pdf["content_type"] != PDF_CONTENT_TYPE:
            raise ValueError(f"{pdf_file_id} is not a PDF (got {pdf['content_type']})")
        if html["content_type"] != HTML_CONTENT_TYPE:
            raise ValueError(f"{html_file_id} is not an HTML (got {html['content_type']})")

        now = _now()
        row = {
            "id": uuid.uuid4().hex,
            "pdf_file_id": pdf_file_id,
            "html_file_id": html_file_id,
            "created_at": now,
            "update_at": now,
        }
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO review_cases (id, pdf_file_id, html_file_id, created_at, update_at) "
                "VALUES (:id, :pdf_file_id, :html_file_id, :created_at, :update_at)",
                row,
            )
        return row

    def get_review_case(self, review_case_id: str) -> dict:
        with self._connect() as conn:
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
        current = self.get_review_case(review_case_id)
        html_row, _deduplicated = self.save_file(
            current["html_filename"],
            HTML_CONTENT_TYPE,
            html.encode("utf-8"),
        )
        update_at = _now()

        with self._connect() as conn:
            result = conn.execute(
                """
                UPDATE review_cases
                SET html_file_id = ?, update_at = ?
                WHERE id = ?
                """,
                (html_row["id"], update_at, review_case_id),
            )
            if result.rowcount == 0:
                raise ReviewCaseNotFound(review_case_id)

        return self.get_review_case(review_case_id)

    def delete_review_case(self, review_case_id: str) -> None:
        """Delete a review case and remove its files if no other case references them."""
        current = self.get_review_case(review_case_id)
        candidate_file_ids = {current["pdf_file_id"], current["html_file_id"]}
        file_ids_to_remove: list[str] = []

        with self._connect() as conn:
            result = conn.execute("DELETE FROM review_cases WHERE id = ?", (review_case_id,))
            if result.rowcount == 0:
                raise ReviewCaseNotFound(review_case_id)

            for file_id in candidate_file_ids:
                reference_count = conn.execute(
                    """
                    SELECT COUNT(*)
                    FROM review_cases
                    WHERE pdf_file_id = ? OR html_file_id = ?
                    """,
                    (file_id, file_id),
                ).fetchone()[0]
                if reference_count == 0:
                    conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
                    file_ids_to_remove.append(file_id)

        for file_id in file_ids_to_remove:
            path = self.files_dir / file_id
            if path.exists():
                path.unlink()

    def list_review_cases(self, page: int = 1, size: int = 10) -> tuple[list[dict], int]:
        """Return review cases newest-first with file names for display."""
        page = max(page, 1)
        size = min(max(size, 1), 100)
        offset = (page - 1) * size
        with self._connect() as conn:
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


def get_store(request: Request) -> Store:
    """The process-wide Store, attached to app.state during app creation."""
    return request.app.state.store
