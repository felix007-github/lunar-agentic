"""Atomic, idempotent intake of complete producer-owned run snapshots."""

import json
import sqlite3
from contextlib import closing

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.execution.contracts import validate_snapshot


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def conflict():
    raise ServiceError(409, "运行快照与已保存的身份、事件或版本冲突。")


def check_identity(old, value):
    if (any(old[key] != value[key] for key in ("id", "application", "createdAt", "execution"))
            or any(old["subject"][key] != value["subject"][key] for key in ("type", "id"))):
        conflict()


def check_bindings(old, value):
    if old['status'] in ('completed', 'failed', 'cancelled', 'interrupted') and value['status'] != old['status']:
        conflict()
    if "revision" in old["subject"] and old["subject"]["revision"] != value["subject"].get("revision"):
        conflict()
    for key in ("turnId", "conversationId"):
        if key in old["correlation"] and old["correlation"][key] != value["correlation"].get(key):
            conflict()
    previous = old["correlation"].get("requestIds", [])
    if value["correlation"].get("requestIds", [])[:len(previous)] != previous:
        conflict()
    if old["kind"] != value["kind"] and not (
        old["application"] == "studio" and old["kind"] == "document-chat"
        and value["kind"] in ("document-summary", "document-edit")
    ):
        conflict()


class RunRepository:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS execution_runs(
                    application TEXT NOT NULL,id TEXT NOT NULL,revision INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,data TEXT NOT NULL,PRIMARY KEY(application,id));
                CREATE TABLE IF NOT EXISTS execution_events(
                    application TEXT NOT NULL,run_id TEXT NOT NULL,id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,data TEXT NOT NULL,
                    PRIMARY KEY(application,run_id,sequence),UNIQUE(application,run_id,id));
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def ingest(self, snapshot):
        value = validate_snapshot(snapshot)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM execution_runs WHERE application=? AND id=?",
                             (value["application"], value["id"])).fetchone()
            previous_events = 0
            if row:
                old = json.loads(row[0])
                check_identity(old, value)
                overlap = min(len(old["events"]), len(value["events"]))
                if encode(old["events"][:overlap]) != encode(value["events"][:overlap]):
                    conflict()
                if value["revision"] < old["revision"]:
                    return old
                if value["revision"] == old["revision"]:
                    if encode(old) != encode(value):
                        conflict()
                    return old
                check_bindings(old, value)
                previous_events = len(old["events"])
                if len(value["events"]) < previous_events:
                    conflict()
            for event in value["events"][previous_events:]:
                db.execute("INSERT INTO execution_events VALUES (?,?,?,?,?)", (
                    value["application"], value["id"], event["id"], event["sequence"], encode(event),
                ))
            db.execute("INSERT INTO execution_runs VALUES (?,?,?,?,?) ON CONFLICT(application,id) DO UPDATE SET "
                       "revision=excluded.revision,updated_at=excluded.updated_at,data=excluded.data",
                       (value["application"], value["id"], value["revision"], value["updatedAt"], encode(value)))
        return value

    def detail(self, identifier, application):
        with closing(self.connect()) as db:
            row = db.execute("SELECT data FROM execution_runs WHERE application=? AND id=?",
                             (application, identifier)).fetchone()
            if not row:
                raise ServiceError(404, "运行记录不存在。")
            return json.loads(row[0])

    def listing(self, application=None):
        with closing(self.connect()) as db:
            query = "SELECT data FROM execution_runs"
            args = ()
            if application:
                query += " WHERE application=?"
                args = (application,)
            return [json.loads(row[0]) for row in db.execute(query + " ORDER BY updated_at DESC,application,id LIMIT 100", args)]

    def reset(self, db):
        db.execute("DELETE FROM execution_events")
        db.execute("DELETE FROM execution_runs")
