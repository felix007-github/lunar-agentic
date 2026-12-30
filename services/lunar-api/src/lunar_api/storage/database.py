"""Pooled PostgreSQL connections and repository transaction boundaries."""

from __future__ import annotations

import hashlib
import re
import threading
from collections.abc import Mapping
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

DATABASE_ERRORS = (psycopg.Error,)
_SCHEMA_PREFIX = re.compile(r"[a-z][a-z0-9_]{0,39}")
_WRITE_GENERATIONS: dict[tuple[str, str], int] = {}
_WRITE_GENERATION_LOCK = threading.Lock()
_WRITE_STATEMENT = re.compile(
    r"\s*(?:INSERT|UPDATE|DELETE|ALTER|CREATE|DROP|TRUNCATE|REPLACE|GRANT|REVOKE|COMMENT)\b",
    re.IGNORECASE,
)


def _bump_write_generation(dsn: str, prefix: str) -> None:
    with _WRITE_GENERATION_LOCK:
        key = (dsn, prefix)
        _WRITE_GENERATIONS[key] = _WRITE_GENERATIONS.get(key, 0) + 1


_MODULES = frozenset(
    {
        "auth",
        "documents",
        "search",
        "citations",
        "studio",
        "retrieval",
        "metadata",
    }
)


def _lock_number(value: str) -> int:
    return int.from_bytes(hashlib.sha256(value.encode()).digest()[:8], "big", signed=True)


def _bindings(statement: str, parameters):
    """Translate bound qmark/named markers without interpolating any data."""
    if parameters is None:
        return statement, None
    mapping = isinstance(parameters, Mapping)
    output, index, position = [], 0, 0
    quote = None
    while position < len(statement):
        char = statement[position]
        if quote:
            output.append("%%" if char == "%" else char)
            if char == quote:
                if position + 1 < len(statement) and statement[position + 1] == quote:
                    output.append(quote)
                    position += 1
                else:
                    quote = None
        elif char in {"'", '"'}:
            quote = char
            output.append(char)
        elif statement.startswith("--", position):
            end = statement.find("\n", position)
            end = len(statement) if end < 0 else end
            output.append(statement[position:end].replace("%", "%%"))
            position = end
            continue
        elif statement.startswith("/*", position):
            end = statement.find("*/", position + 2)
            if end < 0:
                raise ValueError("Unclosed SQL comment")
            output.append(statement[position : end + 2].replace("%", "%%"))
            position = end + 2
            continue
        elif char == "?" and not mapping:
            output.append("%s")
            index += 1
        elif char == ":" and mapping and not (position and statement[position - 1] == ":"):
            match = re.match(r":([A-Za-z_][A-Za-z0-9_]*)", statement[position:])
            if match:
                output.append("%(" + match[1] + ")s")
                position += len(match[0])
                continue
            output.append(char)
        else:
            output.append("%%" if char == "%" else char)
        position += 1
    if not mapping and index != len(parameters):
        raise ValueError("SQL binding count does not match its parameters")
    return "".join(output), parameters


class PostgresRow:
    """Named and positional access, matching the existing stores' row contracts."""

    def __init__(self, columns, values):
        self._columns = tuple(columns)
        self._values = tuple(values)

    def keys(self):
        return self._columns

    def __getitem__(self, key):
        return self._values[self._columns.index(key)] if isinstance(key, str) else self._values[key]

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)


class PostgresCursor:
    def __init__(self, cursor, mapping_rows):
        self._cursor = cursor
        self._mapping_rows = mapping_rows

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def _row(self, value):
        if value is None or not self._mapping_rows:
            return value
        return PostgresRow([column.name for column in self._cursor.description], value)

    def fetchone(self):
        return self._row(self._cursor.fetchone())

    def fetchall(self):
        return [self._row(value) for value in self._cursor.fetchall()]

    def __iter__(self):
        return (self._row(value) for value in self._cursor)


class PostgresConnection:
    def __init__(self, database, connection, module, mapping_rows):
        self.database = database
        self.raw = connection
        self.module = module
        self.mapping_rows = mapping_rows
        self.closed = False
        self.dirty = False

    def begin_write(self, module=None):
        # Search and Citations deliberately share one lock and transaction domain.
        module = module or self.module
        domain = "conversations" if module in {"search", "citations"} else module
        self.raw.execute(
            "SELECT pg_advisory_xact_lock(%s)",
            (self._write_lock_key(domain),),
        )

    def begin_conversation_write(self, identifier: str):
        """Serialize one Search conversation while coordinating with tenant-wide writes."""
        if self.module != "search":
            raise ValueError("Scoped conversation writes require the Search module.")
        # Take the shared tenant gate before the exclusive conversation lock.
        # Read application state in the next statement, after both locks are held.
        self.raw.execute(
            """
            WITH tenant_gate AS MATERIALIZED (
                SELECT pg_advisory_xact_lock_shared(%s)
            )
            SELECT pg_advisory_xact_lock(%s) FROM tenant_gate
            """,
            (
                self._write_lock_key("conversations"),
                self._write_lock_key("conversations:chat:" + identifier),
            ),
        )

    def _write_lock_key(self, domain: str) -> int:
        return _lock_number(self.database.schema_prefix + ":write:" + domain)

    def execute(self, statement, parameters=None):
        if _WRITE_STATEMENT.match(statement):
            self.dirty = True
        query, bound = _bindings(statement, parameters)
        return PostgresCursor(self.raw.execute(query, bound), self.mapping_rows)

    def executescript(self, statement):
        self.dirty = True
        # psycopg's simple protocol supports trusted, parameterless DDL batches.
        # DDL never commits the caller's transaction implicitly.
        self.begin_write()
        self.raw.execute(statement, prepare=False)

    def executemany(self, statement, parameters):
        if _WRITE_STATEMENT.match(statement):
            self.dirty = True
        cursor = self.raw.cursor()
        items = list(parameters)
        if items:
            query, _ = _bindings(statement, items[0])
            cursor.executemany(query, items)
        return PostgresCursor(cursor, self.mapping_rows)

    def commit(self):
        self.raw.commit()
        # New generations must only describe writes visible to other connections.
        if self.dirty:
            _bump_write_generation(self.database.dsn, self.database.schema_prefix)
            self.dirty = False

    def rollback(self):
        self.raw.rollback()

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.raw.rollback()
            finally:
                self.database._pool.putconn(self.raw)

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.commit()
        else:
            self.rollback()
        return False


DBConnection = PostgresConnection
DBRow = PostgresRow


def table_columns(connection: DBConnection, table: str) -> set[str]:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", table):
        raise ValueError("Invalid table identifier")
    return {
        row[0]
        for row in connection.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema=current_schema() AND table_name=?",
            (table,),
        )
    }


class PostgresDatabase:
    def __init__(self, dsn: str, schema_prefix: str = "lunar", *, max_size: int = 10):
        if not _SCHEMA_PREFIX.fullmatch(schema_prefix):
            raise ValueError("Database schema prefix must be a lowercase SQL identifier (1-40).")
        if not dsn.startswith(("postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must use PostgreSQL.")
        self.dsn = dsn
        self.schema_prefix = schema_prefix
        self._schemas: set[str] = set()
        self._schema_lock = threading.Lock()
        self._migrations_applied: dict[str, int] = {}
        self._migration_lock = threading.Lock()
        self._pool = ConnectionPool(
            dsn,
            min_size=0,
            max_size=max_size,
            timeout=10,
            open=True,
            kwargs={"connect_timeout": 5, "prepare_threshold": None},
        )

    @property
    def write_generation(self) -> int:
        with _WRITE_GENERATION_LOCK:
            return _WRITE_GENERATIONS.get((self.dsn, self.schema_prefix), 0)

    def __repr__(self):
        return f"PostgresDatabase(schema_prefix={self.schema_prefix!r})"

    def schema_name(self, module: str) -> str:
        if module not in _MODULES:
            raise ValueError("Unknown database module")
        return self.schema_prefix + "_" + module

    def _ensure_schema(self, module):
        schema = self.schema_name(module)
        with self._schema_lock:
            if schema not in self._schemas:
                with self._pool.connection() as connection:
                    connection.execute(
                        "SELECT pg_advisory_xact_lock(%s)", (_lock_number(schema + ":schema"),)
                    )
                    connection.execute(
                        sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema))
                    )
                self._schemas.add(schema)
        return schema

    def connect(self, module: str, *, mapping_rows: bool = False) -> PostgresConnection:
        schema = self._ensure_schema(module)
        return self._open_connection(schema, module, mapping_rows)

    def read_rows(self, statement: sql.Composable, parameters, *, mapping_rows=False):
        """Read qualified tables once, returning tuples or dictionaries for named reads."""
        with self._pool.connection() as connection:
            previous = connection.autocommit
            connection.autocommit = True
            try:
                cursor = connection.execute(statement, parameters)
                if mapping_rows:
                    cursor.row_factory = dict_row
                return cursor.fetchall()
            finally:
                if not connection.closed:
                    connection.autocommit = previous

    def existing_connection(self, module: str, *, mapping_rows: bool = False) -> PostgresConnection:
        """Open a maintenance connection without creating schemas or metadata."""
        schema = self.schema_name(module)
        with self._pool.connection() as check:
            if check.execute("SELECT to_regnamespace(%s)", (schema,)).fetchone()[0] is None:
                raise ValueError("The configured PostgreSQL schema does not exist.")
        return self._open_connection(schema, module, mapping_rows)

    def validate_file_root(self, directory):
        """A migrated metadata store must keep its associated content-addressed files."""
        with self._pool.connection() as connection:
            self._validate_file_root(connection, self.schema_name("metadata"), directory)

    def _validate_file_root(self, connection, metadata_schema, directory):
        table = metadata_schema + ".storage_roots"
        if connection.execute("SELECT to_regclass(%s)", (table,)).fetchone()[0] is None:
            return
        row = connection.execute(
            sql.SQL("SELECT path FROM {} WHERE module='documents'").format(
                sql.Identifier(metadata_schema, "storage_roots")
            )
        ).fetchone()
        self._check_file_root(row[0] if row is not None else None, directory)

    @staticmethod
    def _check_file_root(path, directory):
        if path is not None and Path(path).resolve() != Path(directory).resolve():
            raise ValueError("The document directory does not match the migrated database.")

    def has_owner_documents(self, prefix: str, directory: Path, *, published_only: bool) -> bool:
        """Check registered owner tables through an existing catalog connection."""
        if not _SCHEMA_PREFIX.fullmatch(prefix):
            raise ValueError("Database schema prefix must be a lowercase SQL identifier (1-40).")
        schema = prefix + "_documents"
        metadata_schema = prefix + "_metadata"
        with self._pool.connection() as connection:
            if not published_only:
                row = connection.execute("SELECT to_regclass(%s)", (schema + ".files",))
                return row.fetchone()[0] is not None
            files, retained, references, roots = connection.execute(
                "SELECT to_regclass(%s), to_regclass(%s), to_regclass(%s), to_regclass(%s)",
                (
                    schema + ".files",
                    schema + ".library_files",
                    schema + ".library_references",
                    metadata_schema + ".storage_roots",
                ),
            ).fetchone()
            if files is None:
                return False
            # Keep the normal opening path for older or incompletely initialized schemas.
            if retained is None or references is None:
                return True
            bound_root = sql.SQL("NULL::text")
            if roots is not None:
                bound_root = sql.SQL("(SELECT path FROM {} WHERE module='documents')").format(
                    sql.Identifier(metadata_schema, "storage_roots")
                )
            has_items, path = connection.execute(
                sql.SQL("SELECT EXISTS(SELECT 1 FROM {}) OR EXISTS(SELECT 1 FROM {}), {}").format(
                    sql.Identifier(schema, "library_files"),
                    sql.Identifier(schema, "library_references"),
                    bound_root,
                )
            ).fetchone()
            if not has_items:
                self._check_file_root(path, directory)
            return has_items

    def bind_file_root(self, directory):
        """Bind a new database to its files; preserve migrated bindings exactly."""
        directory = Path(directory).resolve()
        schema = self._ensure_schema("metadata")
        with self._pool.connection() as connection:
            connection.execute(
                "SELECT pg_advisory_xact_lock(%s)",
                (_lock_number(self.schema_prefix + ":file-root"),),
            )
            connection.execute(
                sql.SQL(
                    "CREATE TABLE IF NOT EXISTS {} (module TEXT PRIMARY KEY, path TEXT NOT NULL)"
                ).format(sql.Identifier(schema, "storage_roots"))
            )
            table = sql.Identifier(schema, "storage_roots")
            row = connection.execute(
                sql.SQL("SELECT path FROM {} WHERE module='documents'").format(table)
            ).fetchone()
            if row:
                if Path(row[0]).resolve() != directory:
                    raise ValueError("The document directory does not match the database.")
                return
            files = directory / "files"
            if files.is_dir() and any(files.iterdir()):
                raise ValueError("Existing document files require their registered database.")
            connection.execute(
                sql.SQL("INSERT INTO {} VALUES ('documents', %s)").format(table),
                (str(directory),),
            )

    def _open_connection(self, schema, module, mapping_rows):
        connection = self._pool.getconn()
        try:
            connection.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
            connection.commit()
            return PostgresConnection(self, connection, module, mapping_rows)
        except BaseException:
            connection.rollback()
            self._pool.putconn(connection)
            raise

    def close(self):
        self._pool.close()
