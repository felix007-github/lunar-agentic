"""Explicit PostgreSQL resources owned by a single isolated test."""

import asyncio
import atexit
import os
import re
import runpy
import tempfile
import threading
from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi.testclient import TestClient as FastAPITestClient
from psycopg import sql

from lunar_api.storage.database import PostgresDatabase

_databases = {}
_lock = threading.Lock()
_temporary_roots = []


def postgres_url():
    value = os.environ.get("TEST_DATABASE_URL")
    if not value:
        raise RuntimeError("TEST_DATABASE_URL is required; use scripts/postgres.py test.")
    return value


def database_for(key):
    if isinstance(key, PostgresDatabase):
        return key
    key = str(Path(key).resolve())
    with _lock:
        if key not in _databases:
            _databases[key] = PostgresDatabase(postgres_url(), "test_case_" + uuid4().hex[:20])
        return _databases[key]


def close_databases():
    with _lock:
        databases = list(_databases.values())
        _databases.clear()
    for database in databases:
        database.close()
        prefix = database.schema_prefix
        assert prefix.startswith("test_case_")
        with psycopg.connect(database.dsn, autocommit=True) as connection:
            _drop_owned_schemas(connection, prefix)
    while _temporary_roots:
        _temporary_roots.pop().cleanup()


def isolate_settings_directory(settings):
    if not settings.data_dir.is_absolute():
        temporary = tempfile.TemporaryDirectory(prefix="lunar-pg-tests-")
        _temporary_roots.append(temporary)
        settings.data_dir = Path(temporary.name)
    return settings


atexit.register(close_databases)


def Store(data_dir, *, database=None):
    from lunar_api.documents.storage import Store as DocumentStore

    database = database or database_for(data_dir)
    database.bind_file_root(data_dir)
    return DocumentStore(data_dir, database=database)


def Repository(path, *, database=None):
    from lunar_api.search.storage.repository import Repository as SearchRepository

    if isinstance(path, PostgresDatabase):
        return SearchRepository(path)
    value = SearchRepository(database or database_for(Path(path).parent))
    value.path = Path(path)
    return value


def CitationRepository(path, *, database=None):
    from lunar_api.citations.repository import CitationRepository as CitationStore

    return CitationStore(
        path if isinstance(path, PostgresDatabase) else database or database_for(Path(path).parent)
    )


def RunStore(path, *, database=None):
    from lunar_api.studio.infrastructure.runs import RunStore as Runs

    if isinstance(path, PostgresDatabase):
        return Runs(path)
    value = Runs(database or database_for(path))
    value.path = Path(path)
    return value


def RetrievalStorage(path, *, database=None):
    from lunar_api.studio.infrastructure.storage import RetrievalStorage as Retrieval

    return Retrieval(path if isinstance(path, PostgresDatabase) else database or database_for(path))


def checkpoint_target(key):
    from lunar_api.search.storage.checkpoints import PostgresCheckpointTarget

    database = database_for(key)
    return PostgresCheckpointTarget(database.dsn, database.schema_name("checkpoints"))


class TestClient(FastAPITestClient):
    __test__ = False

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("backend_options", {"loop_factory": asyncio.SelectorEventLoop})
        super().__init__(*args, **kwargs)


def ensure_browser_database_url():
    if not os.environ.get("TEST_DATABASE_URL"):
        script = Path(__file__).resolve().parents[3] / "scripts/postgres.py"
        local = runpy.run_path(str(script))
        os.environ["TEST_DATABASE_URL"] = local["database_url"](
            local["configuration"](), testing=True
        )


def cleanup_schema(prefix):
    if not re.fullmatch(r"test_case_[a-f0-9]{20,32}", prefix):
        raise ValueError("Only an explicit test_case schema prefix may be cleaned up")
    with psycopg.connect(postgres_url(), autocommit=True) as connection:
        _drop_owned_schemas(connection, prefix)


def _drop_owned_schemas(connection, prefix):
    prefixes = [prefix]
    auth_schema = prefix + "_auth"
    table = sql.Identifier(auth_schema, "users")
    if connection.execute("SELECT to_regclass(%s)", (auth_schema + ".users",)).fetchone()[0]:
        for (user_prefix,) in connection.execute(
            sql.SQL("SELECT storage_prefix FROM {}").format(table)
        ).fetchall():
            if user_prefix != prefix:
                if not re.fullmatch(r"user_[a-f0-9]{24}", user_prefix):
                    raise ValueError("Unexpected user namespace in isolated test data")
                prefixes.append(user_prefix)
    for owned in prefixes:
        names = connection.execute(
            "SELECT nspname FROM pg_namespace WHERE left(nspname,%s)=%s",
            (len(owned) + 1, owned + "_"),
        ).fetchall()
        for (name,) in names:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--cleanup-schema", required=True)
    args = parser.parse_args()
    ensure_browser_database_url()
    cleanup_schema(args.cleanup_schema)
