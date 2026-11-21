import hashlib
import json
import sqlite3
from contextlib import closing
from uuid import uuid4

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.storage.store import now
from lunar_api.loop.review.contracts import validate_review
from lunar_api.loop.legal.collection import default_decision


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class ReviewRepository:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS review_cases(id TEXT PRIMARY KEY, source_key TEXT UNIQUE NOT NULL,
                    imported_at TEXT NOT NULL, fingerprint TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS review_audits(id TEXT PRIMARY KEY, case_id TEXT NOT NULL,
                    revision INTEGER NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(case_id,revision));
                CREATE TABLE IF NOT EXISTS review_regressions(id TEXT PRIMARY KEY, case_id TEXT NOT NULL,
                    audit_id TEXT UNIQUE NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS review_collection(case_id TEXT PRIMARY KEY, data TEXT NOT NULL);
            """)

    def connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def reset(self, db):
        for table in ("review_collection", "review_regressions", "review_audits", "review_cases"):
            db.execute(f"DELETE FROM {table}")

    def ingest(self, record, collection=None):
        raw = encode(record)
        digest = hashlib.sha256(raw.encode()).hexdigest()
        source = record["source"]
        key = encode([source["kind"], source["platform"], source["recordId"]])
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id,fingerprint FROM review_cases WHERE source_key=?", (key,)).fetchone()
            if row:
                if row[1] != digest:
                    raise ServiceError(409, "该来源记录已导入且内容不同，请使用新的来源记录 ID 保存独立快照。")
                if collection is not None:
                    db.execute("INSERT OR IGNORE INTO review_collection VALUES (?,?)", (row[0], encode(collection)))
                return row[0], False
            if db.execute("SELECT COUNT(*) FROM review_cases").fetchone()[0] >= 500:
                raise ServiceError(400, "本地审核 MVP 最多保存 500 条记录。")
            identifier = str(uuid4())
            db.execute("INSERT INTO review_cases VALUES (?,?,?,?,?)", (identifier, key, now(), digest, raw))
            if collection is not None:
                db.execute("INSERT INTO review_collection VALUES (?,?)", (identifier, encode(collection)))
            return identifier, True

    def _detail(self, db, identifier):
        row = db.execute("SELECT data,imported_at,fingerprint FROM review_cases WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise ServiceError(404, "审核会话不存在。")
        audits = [{"id": r[0], "revision": r[1], "createdAt": r[2], **json.loads(r[3])} for r in db.execute(
            "SELECT id,revision,created_at,data FROM review_audits WHERE case_id=? ORDER BY revision DESC", (identifier,))]
        regressions = [{"id": r[0], "auditId": r[1], "createdAt": r[2]} for r in db.execute(
            "SELECT id,audit_id,created_at FROM review_regressions WHERE case_id=? ORDER BY created_at DESC", (identifier,))]
        snapshot = json.loads(row[0])
        collection = db.execute("SELECT data FROM review_collection WHERE case_id=?", (identifier,)).fetchone()
        return {**snapshot, "id": identifier, "importedAt": row[1], "fingerprint": row[2],
                "collection": json.loads(collection[0]) if collection else default_decision(snapshot['source']),
                "review": audits[0] if audits else None, "revision": audits[0]["revision"] if audits else 0,
                "audits": audits, "regressions": regressions}

    def detail(self, identifier):
        with closing(self.connect()) as db:
            return self._detail(db, identifier)

    def for_request(self, request_id):
        with closing(self.connect()) as db:
            row=db.execute("SELECT id FROM review_cases WHERE json_extract(data,'$.source.kind')='agent_run' AND json_extract(data,'$.source.recordId')=?",(request_id,)).fetchone()
            if not row:
                raise ServiceError(404, "该业务请求的轨迹尚未采集，请稍后刷新。")
            return self._detail(db,row[0])

    def listing(self):
        with closing(self.connect()) as db:
            ids = [r[0] for r in db.execute("SELECT id FROM review_cases ORDER BY imported_at DESC,id")]
            results = []
            for identifier in ids:
                item = self._detail(db, identifier)
                # The queue never includes the potentially large prompt and tool payloads.
                results.append({k: item[k] for k in ("id", "title", "source", "taskType", "importedAt", "revision", "collection")} | {
                    "verdict": item["review"]["verdict"] if item["review"] else "pending",
                    "reviewer": item["review"]["reviewer"] if item["review"] else "", "regressionCount": len(item["regressions"]),
                    "messageCount": len(item["messages"]), "stepCount": sum(len(t["steps"]) for t in item["turns"]),
                    "coverage": "missing" if not any(t["steps"] for t in item["turns"]) else "complete" if all(t["coverage"] == "complete" for t in item["turns"]) and len(item["turns"]) == sum(m["role"] == "assistant" for m in item["messages"]) else "partial"})
            return results

    def save_review(self, identifier, value):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            record = self._detail(db, identifier)
            if type(value.get("expectedRevision")) is not int or value["expectedRevision"] != record["revision"]:
                raise ServiceError(409, "审核记录已被其他操作更新，请重新载入后再提交。")
            review = validate_review(value, record)
            db.execute("INSERT INTO review_audits VALUES (?,?,?,?,?)", (str(uuid4()), identifier, record["revision"]+1, now(), encode(review)))
            return self._detail(db, identifier)

    def create_regression(self, identifier, expected_revision):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            record = self._detail(db, identifier)
            if type(expected_revision) is not int or expected_revision != record["revision"]:
                raise ServiceError(409, "请基于最新保存的审核版本生成用例。")
            review = record["review"]
            if not review or review["verdict"] != "issue" or not review["expectedBehavior"]:
                raise ServiceError(400, "请先保存‘有问题’的审核，并填写可检查的预期行为。")
            row = db.execute("SELECT id FROM review_regressions WHERE audit_id=?", (review["id"],)).fetchone()
            if row:
                return row[0]
            rid = str(uuid4())
            value = {"schemaVersion": 1, "kind": "human_review_regression", "executionStatus": "not_run",
                     "caseId": identifier, "auditId": review["id"], "reviewRevision": record["revision"],
                     "title": record["title"], "source": record["source"], "sourceFingerprint": record["fingerprint"],
                     "messages": record["messages"], "turns": record["turns"], "review": review,
                     "expectedBehavior": review["expectedBehavior"], "limitation": "人工审核生成的回归规格；尚未执行、评分或验证改进。"}
            db.execute("INSERT INTO review_regressions VALUES (?,?,?,?,?)", (rid, identifier, review["id"], now(), encode(value)))
            return rid

    def regression(self, identifier):
        with closing(self.connect()) as db:
            row = db.execute("SELECT data,created_at FROM review_regressions WHERE id=?", (identifier,)).fetchone()
            if not row:
                raise ServiceError(404, "回归用例不存在。")
            return {**json.loads(row[0]), "id": identifier, "createdAt": row[1]}
