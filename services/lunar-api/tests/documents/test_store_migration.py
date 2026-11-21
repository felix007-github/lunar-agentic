from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from lunar_api.documents.storage.store import Store

_SCHEMA = """
CREATE TABLE files (
    id           TEXT PRIMARY KEY,
    filename     TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size         INTEGER NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE TABLE review_cases (
    id           TEXT PRIMARY KEY,
    pdf_file_id  TEXT NOT NULL REFERENCES files(id),
    html_file_id TEXT NOT NULL REFERENCES files(id),
    created_at   TEXT NOT NULL,
    update_at    TEXT NOT NULL
);
CREATE TABLE chat_messages (
    id             TEXT PRIMARY KEY,
    review_case_id TEXT NOT NULL,
    sequence       INTEGER NOT NULL,
    created_at     TEXT NOT NULL
);
"""

_FILE_ID = "a" * 64


def _create_db(path: Path, *, with_file: bool) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(_SCHEMA)
        if with_file:
            conn.execute(
                "INSERT INTO files VALUES (?, 'doc.html', 'text/html', 1, '2026-01-01')",
                (_FILE_ID,),
            )


def test_renames_legacy_database_when_new_one_is_absent(tmp_path: Path) -> None:
    _create_db(tmp_path / "redline.db", with_file=True)

    store = Store(tmp_path)

    assert store.db_path.name == "lunar-agent.db"
    assert not (tmp_path / "redline.db").exists()
    assert store.get_file(_FILE_ID)["filename"] == "doc.html"


def test_adopts_legacy_database_over_an_empty_new_one(tmp_path: Path) -> None:
    _create_db(tmp_path / "redline.db", with_file=True)
    _create_db(tmp_path / "lunar-agent.db", with_file=False)

    store = Store(tmp_path)

    assert store.get_file(_FILE_ID)["filename"] == "doc.html"
    assert (tmp_path / "lunar-agent.db.pre-migration").is_file()


def test_keeps_new_database_when_it_already_has_rows(tmp_path: Path) -> None:
    _create_db(tmp_path / "redline.db", with_file=False)
    _create_db(tmp_path / "lunar-agent.db", with_file=True)

    store = Store(tmp_path)

    assert store.get_file(_FILE_ID)["filename"] == "doc.html"
    assert (tmp_path / "redline.db").is_file()


def test_creates_a_fresh_database_without_a_legacy_file(tmp_path: Path) -> None:
    store = Store(tmp_path)

    assert store.db_path.is_file()
    assert store.list_review_cases()[0] == []
