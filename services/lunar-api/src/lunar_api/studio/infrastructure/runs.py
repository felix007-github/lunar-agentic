"""Durable Studio run journal, request cache."""

import copy
import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from lunar_api.common.execution_log import log_event

from ..core.errors import ServiceError

TERMINAL = {"completed", "failed", "cancelled", "interrupted"}
MAX_SNAPSHOT_BYTES = 400_000


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def now():
    return datetime.now(UTC).isoformat()


def digest(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def bounded(value, limit=1000):
    raw = encoded(value).encode()

    def redact(item):
        if isinstance(item, dict):
            return {
                key: {"omitted": "html"} if key.lower().endswith("html") else redact(child)
                for key, child in item.items()
            }
        if isinstance(item, list):
            return [redact(child) for child in item]
        return item

    preview = encoded(redact(value)).encode()
    return {
        "preview": preview[:limit].decode("utf-8", errors="ignore"),
        "truncated": len(preview) > limit or preview != raw,
        "digest": hashlib.sha256(raw).hexdigest(),
        "originalBytes": len(raw),
    }


def conflict(message="此执行已结束或请求与保存的快照不一致。"):
    return ServiceError(409, "run-conflict", message)


def review_step(proposal_id):
    return "decision-" + digest(proposal_id)[:32]


class RunStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    @staticmethod
    def run_id(document, turn=None, request_id=None):
        key = [document, "turn" if turn else "request", turn or request_id]
        return "studio-" + digest(key)[:32]

    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            db.executescript(
                "CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY,document TEXT NOT NULL,"
                "turn TEXT,snapshot TEXT NOT NULL,binding TEXT NOT NULL);"
                "CREATE TABLE IF NOT EXISTS run_requests (id TEXT PRIMARY KEY,run_id TEXT NOT NULL,"
                "digest TEXT NOT NULL,request TEXT NOT NULL,mode TEXT NOT NULL,chunk INTEGER,"
                "status TEXT NOT NULL,response TEXT,error TEXT);"
                ""
            )
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @contextmanager
    def _write(self):
        events = []
        with self.transaction() as db:

            def record(snapshot, binding, event, data=None, *, error_code=None):
                self._save(db, snapshot, binding, event, data)
                correlation = snapshot["correlation"]
                fields = {
                    "runId": snapshot["id"],
                    "runStatus": snapshot["status"],
                    "documentId": snapshot["subject"]["id"],
                    "conversationId": correlation.get("conversationId"),
                    "turnId": correlation.get("turnId"),
                    "status": snapshot["status"],
                    "errorCode": error_code,
                }
                if data and "stepId" in data:
                    step = next(item for item in snapshot["steps"] if item["id"] == data["stepId"])
                    fields.update(
                        requestId=step["id"],
                        step=step["kind"],
                        status=step["status"],
                        durationMs=step.get("durationMs"),
                    )
                if data and "outcome" in data:
                    fields["outcome"] = data["outcome"]
                events.append((event, fields))

            yield db, record
        for event, fields in events:
            log_event("studio", event, **fields)

    def _load(self, db, identifier):
        row = db.execute("SELECT * FROM runs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ServiceError(404, "run-not-found", "执行记录不存在。")
        return json.loads(row["snapshot"]), json.loads(row["binding"])

    def _save(self, db, snapshot, binding, event, data=None):
        snapshot["revision"] += 1
        snapshot["updatedAt"] = now()
        snapshot["events"].append(
            {
                "id": f"{snapshot['id']}:{snapshot['revision']}",
                "sequence": snapshot["revision"],
                "type": event,
                "occurredAt": snapshot["updatedAt"],
                "data": data or {},
            }
        )
        if len(encoded(snapshot).encode()) > MAX_SNAPSHOT_BYTES:
            for step in snapshot["steps"]:
                for field in ("input", "output"):
                    value = step.get(field)
                    if isinstance(value, dict) and "preview" in value:
                        value["preview"] = value["preview"][:100]
                        value["truncated"] = True
        payload = encoded(snapshot)
        if len(payload.encode()) > MAX_SNAPSHOT_BYTES:
            raise ServiceError(413, "run-too-large", "执行记录超过受控大小。")
        db.execute(
            "UPDATE runs SET snapshot=?,binding=? WHERE id=?",
            (payload, encoded(binding), snapshot["id"]),
        )

    def _ensure(self, db, record, document, turn, instruction, request_id=None):
        identifier = self.run_id(document, turn, request_id)
        existing = db.execute("SELECT 1 FROM runs WHERE id=?", (identifier,)).fetchone()
        if existing:
            return self._load(db, identifier)
        timestamp = now()
        snapshot = {
            "schemaVersion": "agent-run/v1",
            "id": identifier,
            "application": "studio",
            "kind": "document-chat",
            "title": instruction.strip()[:120] or "Studio 文档任务",
            "subject": {"type": "document", "id": document},
            "correlation": {**({"turnId": turn} if turn else {}), "requestIds": []},
            "status": "running",
            "revision": 0,
            "createdAt": timestamp,
            "updatedAt": timestamp,
            "execution": {
                "engine": "studio-workflow",
                "workflow": "studio-assistant",
                "version": "1",
            },
            "steps": [],
            "artifacts": [],
            "events": [],
        }
        binding = {"documentId": document, "turnId": turn, "instruction": instruction}
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?)",
            (identifier, document, turn, encoded(snapshot), encoded(binding)),
        )
        record(snapshot, binding, "run.created")
        return snapshot, binding

    def begin_turn(self, document, turn, instruction):
        with self._write() as (db, record):
            snapshot, binding = self._ensure(db, record, document, turn, instruction)
            if binding["instruction"] != instruction:
                raise conflict("同一对话轮次不能绑定另一条指令。")
            return snapshot["id"]

    def reserve(self, request, turn=None, claimed_run=None):
        identifier = self.run_id(request["documentId"], turn, request["requestId"])
        if claimed_run is not None and claimed_run != identifier:
            raise conflict("执行编号与当前文档或对话轮次不一致。")
        with self._write() as (db, record):
            old = db.execute(
                "SELECT * FROM run_requests WHERE id=?", (request["requestId"],)
            ).fetchone()
            if old:
                if old["run_id"] != identifier or old["digest"] != digest(request):
                    raise conflict("请求编号已绑定另一份输入，不能重复使用。")
                if old["status"] == "completed":
                    return identifier, json.loads(old["response"])
                if old["error"]:
                    error = json.loads(old["error"])
                    raise ServiceError(error["status"], error["code"], error["message"])
                raise conflict("该请求正在执行，请稍后读取执行记录。")
            snapshot, binding = self._ensure(
                db,
                record,
                request["documentId"],
                turn,
                request["instruction"],
                request["requestId"],
            )
            if snapshot["status"] != "running":
                raise conflict()
            if len(snapshot["steps"]) >= 72:
                raise ServiceError(413, "run-step-limit", "单次文档任务的请求步骤过多。")
            version = request["baseVersion"]
            if "baseVersion" in binding and binding["baseVersion"] != version:
                raise conflict("文档版本已变化，请以新轮次重新执行。")
            conversation = request["conversationId"]
            if binding.get("conversationId", conversation) != conversation:
                raise conflict("同一任务不能切换会话。")
            binding.update(baseVersion=copy.deepcopy(version), conversationId=conversation)
            snapshot["subject"]["revision"] = version["revision"]
            snapshot["correlation"]["conversationId"] = conversation
            mode = request.get("requestMode", "edit")
            if mode != "scope-resolution":
                workflow = "summary" if mode.startswith("summary-") else "edit"
                if binding.get("workflow", workflow) != workflow:
                    raise conflict("同一对话轮次不能切换执行计划。")
                binding["workflow"] = workflow
            if mode.startswith("summary-"):
                snapshot["kind"] = "document-summary"
            chunk = request.get("summaryChunk", {}).get("chunkIndex")
            if mode == "summary-chunk":
                total = request["summaryChunk"]["totalChunks"]
                if binding.get("totalChunks", total) != total:
                    raise conflict("摘要分块总数与原计划不一致。")
                binding["totalChunks"] = total
                if db.execute(
                    "SELECT 1 FROM run_requests WHERE run_id=? AND chunk=?",
                    (identifier, chunk),
                ).fetchone():
                    raise conflict("该摘要分块已经绑定一个请求。")
            if mode == "summary-reduce":
                if db.execute(
                    "SELECT 1 FROM run_requests WHERE run_id=? AND mode='summary-reduce'",
                    (identifier,),
                ).fetchone():
                    raise conflict("同一摘要任务只能归并一次。")
                if "totalChunks" in binding:
                    chunks = db.execute(
                        "SELECT response,status FROM run_requests WHERE run_id=? "
                        "AND mode='summary-chunk' ORDER BY chunk",
                        (identifier,),
                    ).fetchall()
                    if len(chunks) != binding["totalChunks"] or any(
                        item["status"] != "completed" for item in chunks
                    ):
                        raise conflict("摘要分块尚未完整成功，不能归并。")
                    parts = [json.loads(item["response"]) for item in chunks]
                    parts = [
                        {
                            key: part[key]
                            for key in ("chunkIndex", "totalChunks", "overview", "keyPoints")
                        }
                        for part in parts
                    ]
                    if request["context"].get("documentSummaryParts") != parts:
                        raise conflict("摘要归并输入与本轮已完成分块不一致。")
            snapshot["correlation"]["requestIds"].append(request["requestId"])
            snapshot["steps"].append(
                {
                    "id": request["requestId"],
                    "kind": mode,
                    "name": {
                        "summary-chunk": "生成分块摘要",
                        "summary-reduce": "归并全文摘要",
                        "scope-resolution": "判断文档处理范围",
                        "edit": "生成文档回复或提案",
                    }[mode],
                    "status": "running",
                    "startedAt": now(),
                    "input": bounded(request),
                }
            )
            db.execute(
                "INSERT INTO run_requests VALUES (?,?,?,?,?,?,?,NULL,NULL)",
                (
                    request["requestId"],
                    identifier,
                    digest(request),
                    encoded(request),
                    mode,
                    chunk,
                    "running",
                ),
            )
            record(snapshot, binding, "step.started", {"stepId": request["requestId"]})
            return identifier, None

    def finish(self, request_id, result=None, error=None, cancelled=False):
        with self._write() as (db, record):
            row = db.execute("SELECT * FROM run_requests WHERE id=?", (request_id,)).fetchone()
            if row is None or row["status"] != "running":
                return
            snapshot, binding = self._load(db, row["run_id"])
            step = next(item for item in snapshot["steps"] if item["id"] == request_id)
            status = "cancelled" if cancelled else "failed" if error else "completed"
            step.update(status=status, finishedAt=now())
            step["durationMs"] = max(
                0,
                round(
                    (
                        datetime.fromisoformat(step["finishedAt"])
                        - datetime.fromisoformat(step["startedAt"])
                    ).total_seconds()
                    * 1000,
                    2,
                ),
            )
            step["output"] = bounded(
                result
                if error is None
                else {
                    "error": error.message,
                    "code": error.code,
                }
            )
            db.execute(
                "UPDATE run_requests SET status=?,response=?,error=? WHERE id=?",
                (
                    status,
                    encoded(result) if result is not None else None,
                    encoded(
                        {
                            "status": error.status,
                            "code": error.code,
                            "message": error.message,
                        }
                    )
                    if error
                    else None,
                    request_id,
                ),
            )
            if snapshot["status"] == "running":
                if error:
                    snapshot["status"] = "cancelled" if cancelled else "failed"
                    snapshot["error"] = error.message
                elif result["kind"] == "proposal":
                    proposal = result["proposal"]
                    snapshot["kind"] = (
                        "document-summary"
                        if snapshot["kind"] == "document-summary"
                        else "document-edit"
                    )
                    snapshot["status"] = "waiting_for_user"
                    snapshot["artifacts"].append(
                        {
                            "id": proposal["proposalId"],
                            "kind": "document-proposal",
                            "status": "pending",
                            "preview": bounded(proposal, 3000),
                            "metadata": {
                                "proposalId": proposal["proposalId"],
                                "baseVersion": copy.deepcopy(proposal["baseVersion"]),
                                "saveStatus": "not_recorded",
                            },
                        }
                    )
                    snapshot["steps"].append(
                        {
                            "id": review_step(proposal["proposalId"]),
                            "kind": "human-review",
                            "name": "等待用户在编辑器确认",
                            "status": "running",
                            "startedAt": now(),
                        }
                    )
                elif result["kind"] == "message":
                    snapshot["status"] = "completed"
                elif binding["turnId"] is None:
                    snapshot["status"] = "completed"
            record(
                snapshot,
                binding,
                "step." + status,
                {"stepId": request_id},
                error_code=error.code if error else None,
            )

    def decision(self, document, turn, outcome):
        """Persist intent before Core I/O; repeated identical intent is safe to deliver."""
        identifier = self.run_id(document, turn)
        with self._write() as (db, record):
            snapshot, binding = self._load(db, identifier)
            previous = binding.get("decision")
            if previous is not None:
                if previous != outcome:
                    raise conflict("该提案已记录另一项决定，不能改写。")
                return identifier, binding.get("decisionRecorded", False)
            if outcome["outcome"] in ("accepted", "rejected", "obsolete"):
                artifact = next(
                    (
                        item
                        for item in snapshot["artifacts"]
                        if item["id"] == outcome.get("proposalId")
                    ),
                    None,
                )
                if snapshot["status"] != "waiting_for_user" or artifact is None:
                    raise conflict("人工决定不属于当前等待确认的提案。")
            elif snapshot["status"] in TERMINAL:
                return identifier, True
            binding["decision"] = copy.deepcopy(outcome)
            record(snapshot, binding, "decision.pending", {"outcome": outcome["outcome"]})
            return identifier, False

    def finish_decision(self, identifier):
        with self._write() as (db, record):
            snapshot, binding = self._load(db, identifier)
            outcome = binding["decision"]
            decision = outcome["outcome"]
            if binding.get("decisionRecorded"):
                return
            if decision in ("accepted", "rejected", "obsolete"):
                for artifact in snapshot["artifacts"]:
                    if artifact["id"] == outcome["proposalId"]:
                        artifact["status"] = decision
                        artifact["metadata"]["decision"] = copy.deepcopy(outcome)
                        if decision == "accepted":
                            artifact["metadata"]["appliedTo"] = "editor"
                step = next(
                    item
                    for item in snapshot["steps"]
                    if item["id"] == review_step(outcome["proposalId"])
                )
                step.update(
                    status="skipped" if decision == "obsolete" else "completed",
                    finishedAt=now(),
                    output=bounded(outcome),
                )
                snapshot["status"] = "completed"
            elif snapshot["status"] not in TERMINAL:
                snapshot["status"] = "cancelled" if decision == "stopped" else "failed"
                for artifact in snapshot["artifacts"]:
                    if artifact["status"] == "pending":
                        artifact["status"] = "obsolete"
                        artifact["metadata"]["invalidatedBy"] = decision
                for step in snapshot["steps"]:
                    if step["kind"] == "human-review" and step["status"] == "running":
                        step.update(status="skipped", finishedAt=now(), output=bounded(outcome))
            binding["decisionRecorded"] = True
            record(snapshot, binding, "decision.recorded", {"outcome": decision})

    def get(self, identifier):
        if not self.path.exists():
            raise ServiceError(404, "run-not-found", "执行记录不存在。")
        with self.transaction() as db:
            return self._load(db, identifier)[0]

    def list(self, document=None):
        if not self.path.exists():
            return []
        with self.transaction() as db:
            rows = db.execute(
                "SELECT snapshot FROM runs"
                + (" WHERE document=?" if document else "")
                + " ORDER BY rowid DESC LIMIT 100",
                (document,) if document else (),
            ).fetchall()
            return [json.loads(row[0]) for row in rows]

    def interrupt_running(self):
        if not self.path.exists():
            return
        with self._write() as (db, record):
            for row in db.execute("SELECT snapshot,binding FROM runs").fetchall():
                snapshot, binding = json.loads(row[0]), json.loads(row[1])
                changed = snapshot["status"] == "running"
                if changed:
                    snapshot["status"] = "interrupted"
                    snapshot["error"] = "服务重启中断了执行；Studio 暂不支持续跑，请发送新轮次。"
                for step in snapshot["steps"]:
                    waiting = (
                        snapshot["status"] == "waiting_for_user" and step["kind"] == "human-review"
                    )
                    if step["status"] == "running" and not waiting:
                        step.update(status="interrupted", finishedAt=now())
                        changed = True
                if not changed:
                    continue
                error = encoded(
                    {
                        "status": 409,
                        "code": "run-interrupted",
                        "message": "服务重启中断了此步骤，请以新轮次重新执行。",
                    }
                )
                db.execute(
                    "UPDATE run_requests SET status='interrupted',error=? "
                    "WHERE run_id=? AND status='running'",
                    (error, snapshot["id"]),
                )
                record(snapshot, binding, "run.interrupted", error_code="service-restarted")
