"""Versioned, process-memoized schema migrations for module schemas."""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import closing

from .database import DBConnection, PostgresDatabase

type Statement = str | Callable[[DBConnection], None]

_LOCK = threading.Lock()
_REGISTRY: dict[str, dict[int, Statement]] = {}
_GENERATION = 0


def register(module: str, version: int, statement: Statement) -> None:
    """Register one ordered migration; re-registering the same version is idempotent."""
    if not isinstance(version, int) or version < 1:
        raise ValueError("Migration versions must be positive integers.")
    global _GENERATION
    with _LOCK:
        versions = _REGISTRY.setdefault(module, {})
        existing = versions.get(version)
        if existing is not None and existing != statement:
            raise ValueError(f"Migration {module}:{version} is already registered.")
        if existing is None:
            versions[version] = statement
            _GENERATION += 1


def apply_migrations(database: PostgresDatabase, module: str) -> None:
    """Apply missing versions once per database instance and registry generation."""
    with database._migration_lock:
        with _LOCK:
            generation = _GENERATION
            if database._migrations_applied.get(module) == generation:
                return
            migrations = sorted(_REGISTRY.get(module, {}).items())
        with closing(database.connect(module)) as db, db:
            db.executescript(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY,"
                "applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);"
            )
            applied = {row[0] for row in db.execute("SELECT version FROM schema_migrations")}
            for version, statement in migrations:
                if version in applied:
                    continue
                if callable(statement):
                    statement(db)
                else:
                    db.executescript(statement)
                db.execute("INSERT INTO schema_migrations(version) VALUES(?)", (version,))
        database._migrations_applied[module] = generation
