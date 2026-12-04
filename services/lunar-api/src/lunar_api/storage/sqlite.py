"""A single rollback-journal transaction across module-owned SQLite files."""

import re
from contextlib import closing, contextmanager

from ..common.errors import ServiceError


@contextmanager
def atomic_databases(connect, attachments):
    # SQLite requires an on-disk main database and rollback journals for an
    # atomic multi-file commit: https://sqlite.org/lang_attach.html
    with closing(connect()) as db:
        if not db.execute("PRAGMA database_list").fetchone()[2]:
            raise ServiceError(503, "跨模块事务需要磁盘数据库。")
        for schema, path in attachments.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]*", schema) or schema in {"main", "temp"}:
                raise ValueError("Invalid attached database schema")
            path.parent.mkdir(parents=True, exist_ok=True)
            db.execute(f"ATTACH DATABASE ? AS {schema}", (str(path),))
        for schema in ("main", *attachments):
            mode = db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0]
            if mode not in {"delete", "truncate", "persist"}:
                raise ServiceError(503, "当前数据库日志模式不支持跨模块原子操作。")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
