"""Service-owned cache and publication manifests; never opens Core's database."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from ..core.errors import ServiceError


class RetrievalStorage:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        with closing(self.connect()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS embeddings (
                    namespace TEXT NOT NULL, text_hash TEXT NOT NULL, vector TEXT NOT NULL,
                    PRIMARY KEY (namespace, text_hash)
                );
                CREATE TABLE IF NOT EXISTS publications (
                    owner_key TEXT PRIMARY KEY, index_id TEXT NOT NULL UNIQUE,
                    content_digest TEXT NOT NULL, storage_id TEXT NOT NULL,
                    chunk_count INTEGER NOT NULL, namespace TEXT NOT NULL
                );
            """)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        return conn

    def get_embeddings(self, namespace: str, hashes: list[str]) -> dict[str, list[float]]:
        result = {}
        with closing(self.connect()) as conn:
            for offset in range(0, len(hashes), 500):
                batch = hashes[offset : offset + 500]
                placeholders = ",".join("?" for _ in batch)
                rows = conn.execute(
                    f"SELECT text_hash, vector FROM embeddings "
                    f"WHERE namespace = ? AND text_hash IN ({placeholders})",
                    [namespace, *batch],
                ).fetchall()
                result.update({row["text_hash"]: json.loads(row["vector"]) for row in rows})
        return result

    def put_embeddings(self, namespace: str, entries: dict[str, list[float]]) -> None:
        with closing(self.connect()) as conn, conn:
            conn.executemany(
                "INSERT OR REPLACE INTO embeddings VALUES (?, ?, ?)",
                [(namespace, key, json.dumps(vector)) for key, vector in entries.items()],
            )

    def publication(self, index_id: str) -> dict | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT * FROM publications WHERE index_id = ?", (index_id,)
            ).fetchone()
        return dict(row) if row else None

    def active_storage_id(self, owner_key: str) -> str | None:
        with closing(self.connect()) as conn:
            row = conn.execute(
                "SELECT storage_id FROM publications WHERE owner_key = ?", (owner_key,)
            ).fetchone()
        return row["storage_id"] if row else None

    def publish(
        self,
        owner_key: str,
        index_id: str,
        digest: str,
        storage_id: str,
        count: int,
        namespace: str,
        expected_storage_id: str | None,
    ) -> None:
        with closing(self.connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM publications WHERE index_id = ?", (index_id,)
            ).fetchone()
            if existing and existing["content_digest"] != digest:
                raise ServiceError(
                    409, "retrieval-version-conflict", "This version already has different content."
                )
            active = conn.execute(
                "SELECT storage_id FROM publications WHERE owner_key = ?", (owner_key,)
            ).fetchone()
            if (active["storage_id"] if active else None) != expected_storage_id:
                raise ServiceError(
                    409, "retrieval-publish-conflict", "The active index changed; retry indexing."
                )
            conn.execute(
                "INSERT INTO publications VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(owner_key) DO UPDATE SET index_id=excluded.index_id, "
                "content_digest=excluded.content_digest, storage_id=excluded.storage_id, "
                "chunk_count=excluded.chunk_count, namespace=excluded.namespace",
                (owner_key, index_id, digest, storage_id, count, namespace),
            )
