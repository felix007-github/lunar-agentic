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

register(
    "auth",
    4,
    """
    UPDATE library_item_ids AS legacy
    SET local_id = 'html:' || substr(legacy.local_id, 8)
    WHERE legacy.local_id ~ '^review:[0-9a-f]{32}$'
      AND NOT EXISTS (
          SELECT 1 FROM library_item_ids AS current
          WHERE current.owner_id = legacy.owner_id
            AND current.local_id = 'html:' || substr(legacy.local_id, 8)
      );
    CREATE TABLE IF NOT EXISTS library_file_link_migrations (
        owner_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
    );
    """,
)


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

    def rekey_html_aliases(self, owner_id: str, aliases: dict[str, str]) -> None:
        """Keep issued IDs for migrated HTML and finish this owner's one-time backfill."""
        old_ids = ["file:" + file_id for file_id in aliases]
        new_ids = ["html:" + document_id for document_id in aliases.values()]
        with closing(self.database.connect("auth")) as db, db:
            db.begin_write()
            if not db.execute(
                "INSERT INTO library_file_link_migrations (owner_id) VALUES (?) "
                "ON CONFLICT DO NOTHING RETURNING owner_id",
                (owner_id,),
            ).fetchone():
                return
            if aliases:
                db.execute(
                    """
                    UPDATE library_item_ids AS published SET local_id = preferred.new_id
                    FROM (
                        SELECT DISTINCT ON (alias.new_id) legacy.id, alias.new_id
                        FROM unnest(?::text[], ?::text[]) AS alias(old_id, new_id)
                        JOIN library_item_ids AS legacy
                          ON legacy.owner_id = ? AND legacy.local_id = alias.old_id
                        WHERE NOT EXISTS (
                            SELECT 1 FROM library_item_ids AS current
                            WHERE current.owner_id = legacy.owner_id
                              AND current.local_id = alias.new_id
                        )
                        ORDER BY alias.new_id, alias.old_id
                    ) AS preferred WHERE published.id = preferred.id
                    """,
                    (old_ids, new_ids, owner_id),
                )

    def unmigrated_file_ids(self, owner_id: str) -> set[str] | None:
        """Read issued raw file links only until this owner's backfill is complete."""
        with closing(self.database.connect("auth")) as db:
            if db.execute(
                "SELECT 1 FROM library_file_link_migrations WHERE owner_id=?", (owner_id,)
            ).fetchone():
                return None
            return {
                row[0]
                for row in db.execute(
                    "SELECT substr(local_id, 6) FROM library_item_ids "
                    "WHERE owner_id=? AND local_id LIKE 'file:%'",
                    (owner_id,),
                )
            }

    def resolve(self, identifier: str) -> tuple[str, str] | None:
        if not isinstance(identifier, str) or not _PUBLIC_ID.fullmatch(identifier):
            return None
        with closing(self.database.connect("auth")) as db:
            return db.execute(
                "SELECT owner_id,local_id FROM library_item_ids WHERE id=?", (identifier,)
            ).fetchone()

    def resolve_many(self, identifiers: list[str]) -> dict[str, tuple[str, str]]:
        with closing(self.database.connect("auth")) as db:
            return {
                identifier: (owner, local_id)
                for identifier, owner, local_id in db.execute(
                    "SELECT id, owner_id, local_id FROM library_item_ids WHERE id = ANY(?::text[])",
                    (identifiers,),
                )
            }
