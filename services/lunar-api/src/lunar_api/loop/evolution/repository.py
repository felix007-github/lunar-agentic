"""Separate SQLite tables; the existing chat state cache remains unchanged."""
import copy
import json
import sqlite3
from contextlib import closing

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evolution.summary import BASELINE
from lunar_api.loop.storage.store import now


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def baseline_strategy():
    return {"id": "baseline-v0", "instruction": BASELINE, "parentId": None, "createdAt": now(), "baseline": True}


class EvolutionRepository:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS evolution_runs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS evolution_strategies (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS evolution_head (id INTEGER PRIMARY KEY CHECK(id=1), strategy_id TEXT NOT NULL, revision INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS evolution_events (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS evolution_episodes (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS evolution_trials (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL);
            """)
            baseline = baseline_strategy()
            db.execute("INSERT OR IGNORE INTO evolution_strategies VALUES (?,?)", (baseline["id"], encoded(baseline)))
            db.execute("INSERT OR IGNORE INTO evolution_head VALUES (1,?,0)", (baseline["id"],))

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def reset(self, db):
        """Use the caller's chat transaction so all page data resets together."""
        revision = db.execute("SELECT revision FROM evolution_head WHERE id=1").fetchone()[0] + 1
        for table in ("evolution_runs", "evolution_events", "evolution_episodes", "evolution_trials", "evolution_strategies"):
            db.execute(f"DELETE FROM {table}")
        baseline = baseline_strategy()
        db.execute("INSERT INTO evolution_strategies VALUES (?,?)", (baseline["id"], encoded(baseline)))
        db.execute("UPDATE evolution_head SET strategy_id=?,revision=? WHERE id=1", (baseline["id"], revision))

    def head(self):
        with closing(self.connect()) as db:
            strategy_id, revision = db.execute("SELECT strategy_id,revision FROM evolution_head WHERE id=1").fetchone()
            strategy = json.loads(db.execute("SELECT data FROM evolution_strategies WHERE id=?", (strategy_id,)).fetchone()[0])
            return {**strategy, "revision": revision}

    def save_run(self, run):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO evolution_runs VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                       (run["id"], run["createdAt"], encoded(run)))

    def begin_run(self, run):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if any(json.loads(row[0])["status"] in ("queued", "running") for row in db.execute("SELECT data FROM evolution_runs")):
                raise ServiceError(409, "已有未结束的策略验证，请等待或重启服务恢复中断状态。")
            db.execute("INSERT INTO evolution_runs VALUES (?,?,?)", (run["id"], run["createdAt"], encoded(run)))

    def get_run(self, identifier):
        with closing(self.connect()) as db:
            row = db.execute("SELECT data FROM evolution_runs WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise ServiceError(404, "进化记录不存在。")
        return json.loads(row[0])

    def runs(self):
        with closing(self.connect()) as db:
            return [json.loads(row[0]) for row in db.execute("SELECT data FROM evolution_runs ORDER BY created_at DESC LIMIT 30")]

    def event(self, data):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO evolution_events(created_at,data) VALUES (?,?)", (now(), encoded(data)))

    def events(self):
        with closing(self.connect()) as db:
            return [{"id": row[0], "at": row[1], **json.loads(row[2])} for row in db.execute(
                "SELECT id,created_at,data FROM evolution_events ORDER BY id DESC LIMIT 30")]

    def episode(self, data):
        from uuid import uuid4
        identifier = str(uuid4())
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO evolution_episodes VALUES (?,?,?)", (identifier, now(), encoded(data)))
        return identifier

    def episodes(self):
        with closing(self.connect()) as db:
            return [{"id": row[0], "at": row[1], **json.loads(row[2])} for row in db.execute(
                "SELECT id,created_at,data FROM evolution_episodes ORDER BY created_at DESC LIMIT 20")]

    def save_trial(self, trial):
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO evolution_trials VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                       (trial["id"], trial["createdAt"], encoded(trial)))

    def trials(self):
        with closing(self.connect()) as db:
            return [json.loads(row[0]) for row in db.execute("SELECT data FROM evolution_trials ORDER BY created_at DESC LIMIT 6")]

    def finish(self, run, candidate=None):
        """Publish the strategy, pointer, final report and event in one transaction."""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            head_id, revision = db.execute("SELECT strategy_id,revision FROM evolution_head WHERE id=1").fetchone()
            if candidate and (head_id != run["baseStrategy"]["id"] or revision != run["baseStrategy"]["revision"]):
                run.update(status="rejected", reason="验证期间当前策略已改变，拒绝覆盖后续选择。")
                candidate = None
            if candidate:
                db.execute("INSERT INTO evolution_strategies VALUES (?,?)", (candidate["id"], encoded(candidate)))
                db.execute("UPDATE evolution_head SET strategy_id=?,revision=revision+1 WHERE id=1", (candidate["id"],))
                run.update(status="deployed", reason="独立回归有可测改善、所有检查通过且逐项无退步，已自动启用。")
                db.execute("INSERT INTO evolution_events(created_at,data) VALUES (?,?)", (now(), encoded({
                    "type": "deployed", "runId": run["id"], "strategyId": candidate["id"], "parentId": head_id})))
            db.execute("INSERT INTO evolution_runs VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                       (run["id"], run["createdAt"], encoded(run)))

    def rollback(self, expected_id, expected_revision, reason, automatic=False):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            identifier, revision = db.execute("SELECT strategy_id,revision FROM evolution_head WHERE id=1").fetchone()
            if identifier != expected_id or revision != expected_revision:
                raise ServiceError(409, "当前策略已变化，请刷新后再操作。")
            strategy = json.loads(db.execute("SELECT data FROM evolution_strategies WHERE id=?", (identifier,)).fetchone()[0])
            if not strategy.get("parentId"):
                raise ServiceError(400, "当前已经是初始策略。")
            db.execute("UPDATE evolution_head SET strategy_id=?,revision=revision+1 WHERE id=1", (strategy["parentId"],))
            db.execute("INSERT INTO evolution_events(created_at,data) VALUES (?,?)", (now(), encoded({
                "type": "auto_rollback" if automatic else "rollback", "strategyId": identifier,
                "restoredId": strategy["parentId"], "reason": reason})))
        return self.head()

    def interrupt_pending(self):
        for run in self.runs():
            if run["status"] in ("queued", "running"):
                run = copy.deepcopy(run)
                run.update(status="interrupted", stage="服务启动恢复", finishedAt=now(),
                           reason="上次验证因服务中断而停止；不自动重发模型调用，未发布未完成候选。")
                self.save_run(run)
        with closing(self.connect()) as db, db:
            for identifier, data in db.execute("SELECT id,data FROM evolution_trials").fetchall():
                trial = json.loads(data)
                if trial.get("status") == "running":
                    trial.update(status="interrupted", error="服务重启中断了演示，不自动重新调用模型。", finishedAt=now())
                    db.execute("UPDATE evolution_trials SET data=? WHERE id=?", (encoded(trial), identifier))
