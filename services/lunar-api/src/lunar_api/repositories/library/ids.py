"""Platform-wide public IDs for owner-scoped library items."""

import re
from collections.abc import Iterable
from contextlib import closing
from secrets import token_hex

from psycopg import sql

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
        # Already published items need only a single read, without setting
        # search_path or starting an allocation transaction on every snapshot.
        table = sql.Identifier(self.database.schema_name("auth"), "library_item_ids")
        ids = dict(
            self.database.read_rows(
                sql.SQL(
                    "SELECT local_id,id FROM {} WHERE owner_id=%s AND local_id = ANY(%s::text[])"
                ).format(table),
                (owner_id, unique_ids),
            )
        )
        if len(ids) == len(unique_ids):
            return ids
        with closing(self.database.connect("auth")) as db, db:
            # Another publisher may have allocated some or all IDs in the meantime.
            db.begin_write()
            ids = self._lookup(db, owner_id, unique_ids)
            missing = [local_id for local_id in unique_ids if local_id not in ids]
            if not missing:
                return ids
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

    def resolve_registered(self, identifiers: Iterable[str]) -> dict[str, tuple[str, str, str]]:
        """Read public mappings and their owners' current storage identities in one query."""
        valid = list(
            {
                identifier
                for identifier in identifiers
                if isinstance(identifier, str) and _PUBLIC_ID.fullmatch(identifier)
            }
        )
        if not valid:
            return {}
        schema = self.database.schema_name("auth")
        rows = self.database.read_rows(
            sql.SQL("""
                SELECT item.id, item.owner_id, item.local_id, owner.storage_prefix
                FROM {} AS item JOIN {} AS owner ON owner.id = item.owner_id
                WHERE item.id = ANY(%s::text[])
                """).format(
                sql.Identifier(schema, "library_item_ids"), sql.Identifier(schema, "users")
            ),
            (valid,),
        )
        return {
            identifier: (owner_id, local_id, prefix)
            for identifier, owner_id, local_id, prefix in rows
        }

    def registered_html_documents(self, store, owner_id, bindings):
        """Verify public IDs, current storage ownership and publication in one statement."""
        schema = self.database.schema_name("auth")
        query = sql.SQL("""
            SELECT doc.* FROM unnest(%s::text[], %s::text[]) AS expected(public_id, document_id)
            JOIN {items} item ON item.id = expected.public_id
                AND item.local_id = 'html:' || expected.document_id
            JOIN {users} account ON account.id = item.owner_id
            JOIN ({documents}) doc ON doc.id = expected.document_id
            WHERE account.id = %s AND account.storage_prefix = %s AND doc.retained
            """).format(
            documents=store.library_html_query(),
            items=sql.Identifier(schema, "library_item_ids"),
            users=sql.Identifier(schema, "users"),
        )
        return store.database.read_rows(
            query,
            (
                list(bindings),
                [key.removeprefix("html:") for key in bindings.values()],
                owner_id,
                store.database.schema_prefix,
            ),
            mapping_rows=True,
        )
