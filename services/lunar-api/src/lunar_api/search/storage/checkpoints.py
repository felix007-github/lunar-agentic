"""Restricted graph-state persistence in PostgreSQL."""

import asyncio
import hashlib
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row


@dataclass(frozen=True)
class PostgresCheckpointTarget:
    dsn: str = field(repr=False)
    schema: str = "lunar_checkpoints"

    def __post_init__(self):
        if not self.dsn.startswith(("postgresql://", "postgres://")):
            raise ValueError("Checkpoint storage requires PostgreSQL.")
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", self.schema):
            raise ValueError("Invalid checkpoint schema")


def checkpoint_backend(target):
    """Identify execution dependencies without binding to a database location."""
    if target is None:
        return "none", ()
    if not isinstance(target, PostgresCheckpointTarget):
        raise TypeError("A PostgreSQL checkpoint target is required.")
    return "postgresql", ("langgraph-checkpoint-postgres", "psycopg")


def checkpoints_available(target):
    checkpoint_backend(target)
    return target is not None


def checkpoint_serializer():
    # Restoring graph state must never enable arbitrary object reconstruction.
    return JsonPlusSerializer(
        pickle_fallback=False,
        allowed_json_modules=(),
        allowed_msgpack_modules=(),
    )


@asynccontextmanager
async def open_checkpoints(target: PostgresCheckpointTarget):
    if not isinstance(target, PostgresCheckpointTarget):
        raise TypeError("A PostgreSQL checkpoint target is required.")
    async with await AsyncConnection.connect(
        target.dsn,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
        connect_timeout=10,
    ) as connection:
        # Saver setup can contain CONCURRENTLY migrations. Serialize setup
        # and first schema creation outside a transaction. PostgreSQL's
        # IF NOT EXISTS does not serialize concurrent catalog insertions.
        # Runtime writes then commit at each graph step after releasing the lock.
        lock_id = int.from_bytes(
            hashlib.sha256(("lunar-checkpoint-setup:" + target.schema).encode()).digest()[:8],
            "big",
            signed=True,
        )
        # A blocking lock SELECT would keep its statement snapshot alive.
        # CREATE INDEX CONCURRENTLY in setup waits for older snapshots, so a
        # second first-use request must wait outside a database statement.
        while True:
            cursor = await connection.execute(
                "SELECT pg_try_advisory_lock(%s) AS acquired", (lock_id,)
            )
            if (await cursor.fetchone())["acquired"]:
                break
            await asyncio.sleep(0.01)
        try:
            await connection.execute(
                sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(target.schema))
            )
            await connection.execute(
                sql.SQL("SET search_path TO {}").format(sql.Identifier(target.schema))
            )
            saver = AsyncPostgresSaver(connection, serde=checkpoint_serializer())
            await saver.setup()
        finally:
            await connection.execute("SELECT pg_advisory_unlock(%s)", (lock_id,))
        yield saver
