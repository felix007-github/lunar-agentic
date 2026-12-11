"""Platform-wide public IDs for owner-scoped library items."""

import re
from collections.abc import Iterable
from contextlib import closing
from secrets import token_hex

from lunar_api.storage.database import DBConnection, PostgresDatabase
from lunar_api.storage.migrations import apply_migrations, register

_PUBLIC_ID = re.compile(r"[0-9a-f]{12}")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS library_item_ids (
    id TEXT PRIMARY KEY CHECK (id ~ '^[0-9a-f]{12}$'),
    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    local_id TEXT NOT NULL,
    UNIQUE (owner_id, local_id)
);
"""

register("auth", 2, _SCHEMA)


class LibraryIdStore:
    def __init__(self, database: PostgresDatabase):
        self.database = database
        apply_migrations(database, "auth")

    @staticmethod
    def _lookup(db: DBConnection, owner_id: str, local_ids: list[str]) -> dict[str, str]:
        return dict(
            db.execute(
                "SELECT local_id,id FROM library_item_ids "
                "WHERE owner_id=? AND local_id = ANY(?::text[])",
                (owner_id, local_ids),
            )
        )

    def ids_for(self, owner_id: str, local_ids: Iterable[str]) -> dict[str, str]:
        unique_ids = list(dict.fromkeys(local_ids))
        if not unique_ids:
            return {}
        with closing(self.database.connect("auth")) as db, db:
            ids = self._lookup(db, owner_id, unique_ids)
            missing = [local_id for local_id in unique_ids if local_id not in ids]
            if not missing:
                return ids
            db.begin_write()
            for _ in range(8):
                db.execute(
                    "INSERT INTO library_item_ids (owner_id,local_id,id) "
                    "SELECT ?,candidate.local_id,candidate.id "
                    "FROM unnest(?::text[], ?::text[]) AS candidate(local_id,id) "
                    "ON CONFLICT DO NOTHING",
                    (owner_id, missing, [token_hex(6) for _ in missing]),
                )
                ids.update(self._lookup(db, owner_id, missing))
                missing = [local_id for local_id in missing if local_id not in ids]
                if not missing:
                    return ids
            raise RuntimeError("Could not allocate unique Data Bank IDs.")

    def resolve(self, identifier: str) -> tuple[str, str] | None:
        if not isinstance(identifier, str) or not _PUBLIC_ID.fullmatch(identifier):
            return None
        with closing(self.database.connect("auth")) as db:
            return db.execute(
                "SELECT owner_id,local_id FROM library_item_ids WHERE id=?", (identifier,)
            ).fetchone()
