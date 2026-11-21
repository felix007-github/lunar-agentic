"""SQLite-backed graph state, separate from business results and the outbox."""

from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver


@asynccontextmanager
async def open_checkpoints(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Graph state contains data only. Do not enable arbitrary object reconstruction.
    serializer = JsonPlusSerializer(
        pickle_fallback=False, allowed_json_modules=(), allowed_msgpack_modules=(),
    )
    async with aiosqlite.connect(str(path), timeout=10) as connection:
        yield AsyncSqliteSaver(connection, serde=serializer)
