"""Persist source HTML and automatically generated citation results."""

import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from lunar_api.common.errors import ServiceError


def now():
    return datetime.now(UTC).isoformat()


def document_table(schema):
    if schema not in {"main", "citations"}:
        raise ValueError("Invalid citation storage schema")
    return schema + ".citation_documents"


class CitationRepository:
    def __init__(self, path: Path):
        self.path = Path(path)

    def detach_conversation(self, conversation_id, *, connection=None, schema="main"):
        """Keep uploaded documents available after their chat history is deleted."""
        with self.transaction(connection) as db:
            for (raw,) in db.execute(f"SELECT data FROM {document_table(schema)}").fetchall():
                value = json.loads(raw)
                if value.get("conversationId") == conversation_id:
                    value.update(conversationId=None, updatedAt=now())
                    self.save(db, value, schema=schema)

    @staticmethod
    def ensure_schema(db, *, schema="main"):
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {document_table(schema)}"
            "(id TEXT PRIMARY KEY,data TEXT NOT NULL)"
        )

    @contextmanager
    def transaction(self, connection=None):
        if connection is not None:
            yield connection
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            self.ensure_schema(db)
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def load(db, identifier, *, schema="main"):
        row = db.execute(
            f"SELECT data FROM {document_table(schema)} WHERE id=?", (identifier,)
        ).fetchone()
        if not row:
            raise ServiceError(404, "引用标注文档不存在。")
        return json.loads(row[0])

    @staticmethod
    def save(db, value, *, schema="main"):
        db.execute(
            f"INSERT INTO {document_table(schema)} VALUES (?,?) "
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
        schema="main",
    ):
        with self.transaction(connection) as db:
            if db.execute(f"SELECT COUNT(*) FROM {document_table(schema)}").fetchone()[0] >= 200:
                raise ServiceError(400, "当前最多保存 200 份标注文档。")
            value = {
                "id": uuid4().hex,
                "filename": filename,
                "conversationId": conversation_id,
                "instruction": instruction,
                "html": source,
                "createdAt": now(),
                "updatedAt": now(),
                "revision": 1,
                "resultMode": "automatic",
                "analysisStatus": "not_started",
                "textCharacters": characters,
                "existingCount": existing,
                "candidates": [],
                "progress": {"completed": 0, "total": 0},
                "analysisMessage": "尚未识别引用。",
            }
            self.save(db, value, schema=schema)
            return value

    def get(self, identifier):
        with self.transaction() as db:
            return self.load(db, identifier)

    def list(self):
        with self.transaction() as db:
            return sorted(
                [
                    summary(json.loads(row[0]))
                    for row in db.execute("SELECT data FROM citation_documents")
                ],
                key=lambda value: value["updatedAt"],
                reverse=True,
            )

    def update(self, identifier, callback):
        with self.transaction() as db:
            value = self.load(db, identifier)
            callback(value)
            value["updatedAt"] = now()
            value["revision"] += 1
            self.save(db, value)
            return value

    def interrupt_running(self):
        if not self.path.exists():
            return
        with self.transaction() as db:
            for row in db.execute("SELECT data FROM citation_documents").fetchall():
                value = json.loads(row[0])
                if value["analysisStatus"] == "running":
                    value.update(
                        analysisStatus="interrupted",
                        analysisMessage="服务重启中断了识别，可手动重试；未写入任何候选标记。",
                        revision=value["revision"] + 1,
                        updatedAt=now(),
                    )
                    self.save(db, value)

    def finalize_legacy_results(self):
        """Make saved candidates downloadable without running a model again."""
        if not self.path.exists():
            return []
        changed = []
        with self.transaction() as db:
            for row in db.execute("SELECT data FROM citation_documents").fetchall():
                value = json.loads(row[0])
                if value["analysisStatus"] != "completed" or value.get("resultMode") == "automatic":
                    continue
                for candidate in value["candidates"]:
                    if candidate["status"] == "pending":
                        candidate["status"] = "accepted"
                value.update(
                    resultMode="automatic", revision=value["revision"] + 1, updatedAt=now()
                )
                value["analysisMessage"] = result_message(value)
                self.save(db, value)
                changed.append(value)
        return changed


def require_revision(value, revision):
    if type(revision) is not int or value["revision"] != revision:
        raise ServiceError(409, "文档状态已更新，请刷新后再操作。")


def result_message(value):
    count = sum(candidate["status"] == "accepted" for candidate in value["candidates"])
    return (
        f"已生成 {count} 处引用标注，可查看或下载 HTML。"
        if count
        else "未发现新的引用，原有标记保持不变。"
    )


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
