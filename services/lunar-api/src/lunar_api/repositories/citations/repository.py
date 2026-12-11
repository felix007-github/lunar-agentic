"""Persist conversation HTML and read historically saved citation results."""

import json
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from lunar_api.common.errors import ServiceError
from lunar_api.storage.database import PostgresDatabase
from lunar_api.storage.migrations import apply_migrations, register


def now():
    return datetime.now(UTC).isoformat()


def _create_schema(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS citation_documents(id TEXT PRIMARY KEY,data TEXT NOT NULL)"
    )


register("citations", 1, _create_schema)


class CitationRepository:
    def __init__(self, database: PostgresDatabase):
        self.database = database
        apply_migrations(database, "citations")

    def _table(self):
        return self.database.schema_name("citations") + ".citation_documents"

    def detach_conversation(self, conversation_id, *, connection=None):
        """Keep uploaded documents available after their chat history is deleted."""
        with self.transaction(connection) as db:
            for (raw,) in db.execute(f"SELECT data FROM {self._table()}").fetchall():
                value = json.loads(raw)
                if value.get("conversationId") == conversation_id:
                    value.update(conversationId=None, updatedAt=now())
                    self.save(db, value)

    @contextmanager
    def transaction(self, connection=None):
        if connection is not None:
            yield connection
            return
        with closing(self.database.connect("citations")) as db, db:
            db.begin_write()
            yield db

    def load(self, db, identifier):
        row = db.execute(f"SELECT data FROM {self._table()} WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise ServiceError(404, "HTML 附件不存在。")
        return json.loads(row[0])

    def save(self, db, value):
        db.execute(
            f"INSERT INTO {self._table()} VALUES (?,?) "
            "ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            (value["id"], json.dumps(value, ensure_ascii=False, allow_nan=False)),
        )

    def create(
        self,
        filename,
        source,
        characters,
        existing,
        conversation_id=None,
        instruction="",
        *,
        connection=None,
    ):
        with self.transaction(connection) as db:
            if db.execute(f"SELECT COUNT(*) FROM {self._table()}").fetchone()[0] >= 200:
                raise ServiceError(400, "当前最多保存 200 份 HTML 附件。")
            value = {
                "id": uuid4().hex,
                "filename": filename,
                "conversationId": conversation_id,
                "instruction": instruction,
                "html": source,
                "createdAt": now(),
                "updatedAt": now(),
                "revision": 1,
                "textCharacters": characters,
                "existingCount": existing,
                "candidates": [],
            }
            self.save(db, value)
            return value

    def get(self, identifier):
        with self.transaction() as db:
            return self.load(db, identifier)


def summary(value):
    return {
        key: item
        for key, item in value.items()
        if key not in {"html", "candidates", "analysisToken"}
    } | {
        "counts": {
            status: sum(candidate["status"] == status for candidate in value["candidates"])
            for status in ("pending", "accepted", "rejected")
        },
        "candidateCount": len(value["candidates"]),
    }
