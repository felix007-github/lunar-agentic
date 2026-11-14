import json
import sqlite3
from contextlib import closing

from rsi_memory.core.protocol import ServiceError
from rsi_memory.storage.store import now


def encoded(value):
    return json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False)


class LegalRepository:
    def __init__(self,path):
        self.path=path
        with closing(self.connect()) as db,db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS legal_runs(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS legal_memory(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,data TEXT NOT NULL);
            """)

    def connect(self):
        return sqlite3.connect(self.path,timeout=5)

    def save_run(self,run,begin=False):
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            if begin and any(json.loads(r[0])["status"] in ("running","queued","publishing") for r in db.execute("SELECT data FROM legal_runs")):
                raise ServiceError(409,"已有未完成的法律 Agent 验证，请等待或重启服务标记中断。")
            db.execute("INSERT INTO legal_runs VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",(run["id"],run["createdAt"],encoded(run)))

    def run(self,identifier):
        with closing(self.connect()) as db:
            row=db.execute("SELECT data FROM legal_runs WHERE id=?",(identifier,)).fetchone()
            if not row:raise ServiceError(404,"法律 Agent 运行记录不存在。")
            return json.loads(row[0])

    def runs(self):
        with closing(self.connect()) as db:
            return [json.loads(r[0]) for r in db.execute("SELECT data FROM legal_runs ORDER BY created_at DESC LIMIT 10")]

    def for_review(self,identifier):
        with closing(self.connect()) as db:
            return [json.loads(r[0]) for r in db.execute("SELECT data FROM legal_runs WHERE json_extract(data,'$.source.reviewId')=? ORDER BY created_at DESC LIMIT 5",(identifier,))]

    def memory(self,value):
        with closing(self.connect()) as db,db:
            db.execute("INSERT INTO legal_memory VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",(value["id"],value["createdAt"],encoded(value)))

    def memories(self):
        with closing(self.connect()) as db:
            return [json.loads(r[0]) for r in db.execute("SELECT data FROM legal_memory ORDER BY created_at DESC LIMIT 10")]

    def finish(self,run,memory):
        with closing(self.connect()) as db,db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE legal_runs SET data=? WHERE id=?",(encoded(run),run["id"]))
            if memory:db.execute("INSERT INTO legal_memory VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",(memory["id"],memory["createdAt"],encoded(memory)))

    def interrupt_pending(self):
        for run in self.runs():
            if run["status"] in ("running","queued","publishing"):
                run.update(status="interrupted",reason="服务重启，未完成验证不会自动重发或发布。")
                memory=next((m for m in self.memories() if m.get("runId")==run["id"]),None)
                if memory:memory["status"]="interrupted"
                self.finish(run,memory)

    def reset(self,db):
        db.execute("DELETE FROM legal_runs")
        db.execute("DELETE FROM legal_memory")
